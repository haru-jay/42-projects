"""Transactional task planning, requirements and policy decisions."""

from psycopg.types.json import Jsonb

from crewloom_core.api.access import DomainError, missing, role_allows
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import reservations
from crewloom_core.db.knowledge import archive_node, create_node


def _conflict():
    return DomainError(409, s.ErrorCode.REVISION_CONFLICT, "The resource has changed")


def _roles(ctx):
    return [role.value for role in s.RoleEnum if role_allows(ctx.role, role.value)]


def _event(ctx, task_id, *, kind="TASK_CHANGED", resource_id=None):
    event = s.TaskEventData(task_node_id=task_id, event_type=kind, resource_id=resource_id)
    ctx.db.execute("""
        INSERT INTO core.outbox_events (pool_id, pool_revision, event_type, payload) VALUES (%s,%s,%s,%s)
    """, (ctx.pool_id, ctx.pool_revision + 1, kind, Jsonb(event.model_dump(mode="json", exclude_none=True))))


def _nodes_visible(ctx, ids, *, active=False):
    if not ids:
        return True
    count, = ctx.db.execute("""
        SELECT count(*) FROM core.node_visibility
        WHERE pool_id = %s AND node_id = ANY(%s) AND min_role = ANY(%s)
          AND (NOT %s OR NOT archived)
    """, (ctx.pool_id, ids, _roles(ctx), active)).fetchone()
    return count == len(set(ids))


def _plan_visible(ctx, goals, milestone_id, *, active=True):
    if milestone_id is not None:
        milestone = ctx.db.execute("""
            SELECT goal_node_ids FROM core.milestones WHERE pool_id = %s AND milestone_id = %s
        """, (ctx.pool_id, milestone_id)).fetchone()
        if milestone is None or not _nodes_visible(ctx, milestone[0], active=active):
            return False
    return _nodes_visible(ctx, goals, active=active)


def _validate_plan(ctx, plan):
    if not _plan_visible(ctx, plan.goal_node_ids, plan.milestone_id, active=True):
        raise missing()
    ids = plan.assignee_user_ids
    if ids:
        count, = ctx.db.execute("""
            SELECT count(*) FROM core.actor_snapshots
            WHERE pool_id = %s AND user_id = ANY(%s) AND is_active
        """, (ctx.pool_id, ids)).fetchone()
        if count != len(set(ids)):
            raise missing()


def _append_plan(ctx, task_id, revision, description, plan, *, changed_by=None):
    ctx.db.execute("""
        INSERT INTO core.task_planning_revisions (pool_id, task_node_id, revision, description,
            assignee_user_ids, due_date, milestone_id, goal_node_ids, changed_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
    """, (ctx.pool_id, task_id, revision, description, Jsonb(plan.assignee_user_ids),
          plan.due_date, plan.milestone_id, Jsonb(plan.goal_node_ids), changed_by or ctx.actor))


def initialize_task(ctx, node: s.NodeCreateRequest, task: s.TaskCreateRequest | None = None, *, changed_by=None):
    """Called by every path creating a TASK knowledge node inside its transaction."""
    if task is None:
        task = s.TaskCreateRequest(task_node_id=node.node_id, title=node.content.title,
                                   description=node.content.content_markdown)
    _validate_plan(ctx, task)
    ctx.db.execute("""
        INSERT INTO core.tasks (pool_id, task_node_id, work_kind) VALUES (%s,%s,%s)
    """, (ctx.pool_id, node.node_id, task.work_kind))
    _append_plan(ctx, node.node_id, 1, task.description, task, changed_by=changed_by)
    ctx.db.execute("""
        INSERT INTO core.task_requirement_revisions
            (pool_id, task_node_id, requirements_revision, state, reason)
        VALUES (%s,%s,1,'DRAFT',%s)
    """, (ctx.pool_id, node.node_id, node.change_reason))
    _event(ctx, node.node_id)


def create_task(ctx, task, reason="Task created", *, created_by=None, approved_by=None, min_role="GUEST"):
    node = s.NodeCreateRequest(node_id=task.task_node_id, node_type="TASK", change_reason=reason, min_role=min_role,
        content=s.KnowledgeContent(title=task.title, content_markdown=task.description))
    create_node(ctx, node, task=task, created_by=created_by, approved_by=approved_by)
    return read_task(ctx, task.task_node_id)


def archive_task(ctx, node_id):
    ctx.db.execute("""
        UPDATE core.tasks SET lifecycle = 'ARCHIVED' WHERE pool_id = %s AND task_node_id = %s
    """, (ctx.pool_id, node_id))
    _event(ctx, node_id)


def _tasks(ctx, task_id=None, status=None):
    rows = ctx.db.execute("""
        SELECT t.task_node_id, p.revision, r.content->>'title', r.content->>'content_markdown',
               t.work_kind, p.due_date, p.milestone_id, p.goal_node_ids, t.lifecycle,
               COALESCE((
                   SELECT jsonb_agg(jsonb_build_object('user_id', a.user_id, 'display_name',
                       a.display_name, 'role', a.role, 'domain_label', a.domain_label,
                       'is_active', a.is_active) ORDER BY ref.ordinality)
                   FROM jsonb_array_elements_text(p.assignee_user_ids) WITH ORDINALITY ref(id, ordinality)
                   JOIN core.actor_snapshots a ON a.pool_id = t.pool_id AND a.user_id = ref.id
               ), '[]')
        FROM core.tasks t
        JOIN core.node_visibility n ON (n.pool_id, n.node_id) = (t.pool_id, t.task_node_id)
        JOIN core.node_revisions r ON (r.pool_id, r.node_id, r.revision_number) =
                                       (n.pool_id, n.node_id, n.current_revision)
        JOIN core.task_planning_revisions p ON (p.pool_id, p.task_node_id, p.revision) =
                                               (t.pool_id, t.task_node_id, t.current_planning_revision)
        JOIN core.task_planning_revisions first ON (first.pool_id, first.task_node_id, first.revision) =
                                                   (t.pool_id, t.task_node_id, 1)
        WHERE t.pool_id = %s AND n.min_role = ANY(%s)
          AND (%s::text IS NULL OR t.task_node_id = %s) AND (%s::text IS NULL OR t.lifecycle = %s)
        ORDER BY first.created_at, t.task_node_id
    """, (ctx.pool_id, _roles(ctx), task_id, task_id, status, status)).fetchall()
    return [s.TaskView(task_node_id=id_, planning_revision=rev, title=title, description=description,
        work_kind=kind, due_date=due, milestone_id=milestone, goal_node_ids=goals,
        lifecycle=state, assignees=actors)
        for id_, rev, title, description, kind, due, milestone, goals, state, actors in rows
        if _plan_visible(ctx, goals, milestone)]


def read_task(ctx, task_id, *, writable=False):
    items = _tasks(ctx, task_id)
    if not items or (writable and not _nodes_visible(ctx, [task_id], active=True)):
        raise missing()
    return items[0]


def task_list(ctx, query):
    return ctx.page(_tasks(ctx, query.task_node_id, query.status), query,
                    key=lambda item: item.task_node_id)


def lifecycle(ctx, task_id, command):
    task = read_task(ctx, task_id, writable=True)
    if task.lifecycle != command.expected_lifecycle:
        raise _conflict()
    if command.lifecycle == "DONE":
        has_scope, = ctx.db.execute("""
            SELECT active_change_scope_hash IS NOT NULL OR active_run_id IS NOT NULL
            FROM core.tasks WHERE pool_id=%s AND task_node_id=%s
        """, (ctx.pool_id, task_id)).fetchone()
        if task.work_kind == "CODE" or has_scope:
            raise DomainError(409, s.ErrorCode.PLAN_NOT_READY, "Completing a repository change requires a committed integration")
    if command.lifecycle == "ARCHIVED":
        if not role_allows(ctx.role, "REVIEWER"):
            raise DomainError(403, s.ErrorCode.FORBIDDEN, "Reviewer access required to archive a task")
        revision, = ctx.db.execute("SELECT current_revision FROM core.node_visibility WHERE pool_id=%s AND node_id=%s",
                                   (ctx.pool_id, task_id)).fetchone()
        archive_node(ctx, task_id, s.NodeArchiveRequest(expected_current_revision=revision, reason=command.reason))
        return task.model_copy(update={"lifecycle": "ARCHIVED"})
    result = ctx.db.execute("""
        UPDATE core.tasks SET lifecycle = %s
        WHERE pool_id = %s AND task_node_id = %s AND lifecycle = %s
    """, (command.lifecycle, ctx.pool_id, task_id, command.expected_lifecycle))
    if not result.rowcount:
        raise _conflict()
    _event(ctx, task_id)
    return task.model_copy(update={"lifecycle": command.lifecycle})


def requirements(ctx, task_id):
    if not _nodes_visible(ctx, [task_id]):
        raise missing()
    row = ctx.db.execute("""
        SELECT r.requirements_revision, r.state, ARRAY(
            SELECT i.node_id FROM core.task_requirement_items i
            WHERE (i.pool_id, i.task_node_id, i.requirements_revision) =
                  (r.pool_id, r.task_node_id, r.requirements_revision) ORDER BY i.node_id)
        FROM core.tasks t JOIN core.task_requirement_revisions r
          ON (r.pool_id, r.task_node_id, r.requirements_revision) =
             (t.pool_id, t.task_node_id, t.current_requirements_revision)
        WHERE t.pool_id = %s AND t.task_node_id = %s
    """, (ctx.pool_id, task_id)).fetchone()
    if row is None or not _nodes_visible(ctx, row[2]):
        raise missing()
    return s.TaskRequirementsView(task_node_id=task_id, requirements_revision=row[0],
                                  state=row[1], binding_node_ids=row[2])


def update_requirements(ctx, task_id, command):
    if not _nodes_visible(ctx, [task_id, *command.binding_node_ids], active=True):
        raise missing()
    old = requirements(ctx, task_id)
    if old.requirements_revision != command.expected_requirements_revision:
        raise _conflict()
    reservations.require_task_unreserved(ctx, task_id)
    revision = old.requirements_revision + 1
    result = ctx.db.execute("""
        UPDATE core.tasks SET current_requirements_revision = %s
        WHERE pool_id = %s AND task_node_id = %s AND current_requirements_revision = %s
    """, (revision, ctx.pool_id, task_id, old.requirements_revision))
    if not result.rowcount:
        raise _conflict()
    ctx.db.execute("""
        INSERT INTO core.task_requirement_revisions
            (pool_id, task_node_id, requirements_revision, state, reason, approved_by)
        VALUES (%s,%s,%s,%s,%s,%s)
    """, (ctx.pool_id, task_id, revision, command.state, command.reason,
          ctx.actor if command.state == "APPROVED" else None))
    ctx.db.execute("""
        INSERT INTO core.task_requirement_items (pool_id, task_node_id, requirements_revision, node_id)
        SELECT %s, %s, %s, unnest(%s::text[])
    """, (ctx.pool_id, task_id, revision, command.binding_node_ids))
    _event(ctx, task_id, kind="REQUIREMENTS_CHANGED")
    return s.TaskRequirementsView(task_node_id=task_id, requirements_revision=revision,
                                  state=command.state, binding_node_ids=sorted(command.binding_node_ids))


def _policy(ctx, category):
    return ctx.db.execute("""
        SELECT revision, policy->>%s FROM core.pool_policy_revisions
        WHERE pool_id = %s ORDER BY revision DESC LIMIT 1
    """, (category, ctx.pool_id)).fetchone()


def _initial_status(mode):
    return {"AUTO": "APPLIED", "APPROVAL_REQUIRED": "PENDING", "NOTIFY_ONLY": "NOTIFIED"}[mode]


def _decision(status, decision):
    if decision == "REVOKE":
        raise DomainError(422, s.ErrorCode.VALIDATION_ERROR, "This proposal supports APPROVE and REJECT")
    if status != "PENDING":
        raise _conflict()
    return "REJECTED" if decision == "REJECT" else "APPLIED"


def _apply_plan(ctx, task, plan, *, changed_by=None):
    updated = ctx.db.execute("""
        UPDATE core.tasks SET current_planning_revision = current_planning_revision + 1
        WHERE pool_id = %s AND task_node_id = %s AND current_planning_revision = %s
        RETURNING current_planning_revision
    """, (ctx.pool_id, task.task_node_id, plan.expected_planning_revision)).fetchone()
    if updated is None:
        return "CONFLICT"
    _append_plan(ctx, task.task_node_id, updated[0], task.description, plan, changed_by=changed_by)
    return "APPLIED"


def propose_planning(ctx, task_id, plan):
    task = read_task(ctx, task_id, writable=True)
    _validate_plan(ctx, plan)
    revision, mode = _policy(ctx, "schedule_and_assignee_change")
    status = _initial_status(mode)
    if plan.expected_planning_revision != task.planning_revision:
        status = "CONFLICT"
    elif status == "APPLIED":
        status = _apply_plan(ctx, task, plan, changed_by="policy-applier")
    change_id, = ctx.db.execute("""
        INSERT INTO core.planning_changes (pool_id, task_node_id, expected_planning_revision,
            proposed, status, policy_revision, proposed_by, resolved_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING change_id
    """, (ctx.pool_id, task_id, plan.expected_planning_revision, Jsonb(plan.model_dump(mode="json")),
          status, revision, ctx.actor, "policy-applier" if status == "APPLIED" else None)).fetchone()
    _event(ctx, task_id, resource_id=change_id)
    return s.PlanningChangeView(change_id=change_id, task_node_id=task_id, status=status,
                                policy_revision=revision, proposed=plan)


def _planning_changes(ctx, *, change_id=None, task_id=None, status=None):
    rows = ctx.db.execute("""
        SELECT c.change_id, c.task_node_id, c.status, c.policy_revision, c.proposed
        FROM core.planning_changes c JOIN core.node_visibility n
          ON (n.pool_id, n.node_id) = (c.pool_id, c.task_node_id)
        WHERE c.pool_id = %s AND n.min_role = ANY(%s) AND c.min_role = ANY(%s) AND (%s::uuid IS NULL OR c.change_id = %s)
          AND (%s::text IS NULL OR c.task_node_id = %s) AND (%s::text IS NULL OR c.status = %s)
        ORDER BY c.created_at, c.change_id
    """, (ctx.pool_id, _roles(ctx), _roles(ctx), change_id, change_id, task_id, task_id, status, status)).fetchall()
    return [s.PlanningChangeView(change_id=id_, task_node_id=task, status=state,
                policy_revision=revision, proposed=plan) for id_, task, state, revision, plan in rows
            if _plan_visible(ctx, plan["goal_node_ids"], plan["milestone_id"])]


def planning_change(ctx, change_id):
    items = _planning_changes(ctx, change_id=change_id)
    if not items:
        raise missing()
    return items[0]


def planning_list(ctx, query):
    items = _planning_changes(ctx, task_id=query.task_node_id, status=query.status)
    return ctx.page(items, query, key=lambda item: str(item.change_id))


def decide_planning(ctx, change_id, decision):
    change = planning_change(ctx, change_id)
    status = _decision(change.status, decision.decision)
    if status == "APPLIED":
        task = read_task(ctx, change.task_node_id, writable=True)
        _validate_plan(ctx, change.proposed)
        status = _apply_plan(ctx, task, change.proposed)
        if status == "APPLIED":
            ctx.db.execute("""
                UPDATE core.knowledge_nodes n SET min_role=c.min_role FROM core.planning_changes c
                WHERE c.pool_id=%s AND c.change_id=%s AND (n.pool_id,n.node_id)=(c.pool_id,c.task_node_id)
                    AND core.role_rank(n.min_role)<core.role_rank(c.min_role)
            """, (ctx.pool_id, change_id))
    updated = ctx.db.execute("""
        UPDATE core.planning_changes SET status = %s, resolved_by = %s
        WHERE pool_id = %s AND change_id = %s AND status = 'PENDING'
    """, (status, ctx.actor, ctx.pool_id, change_id))
    if not updated.rowcount:
        raise _conflict()
    _event(ctx, change.task_node_id, resource_id=change_id)
    return change.model_copy(update={"status": status})


def _target_available(ctx, node_id):
    row = ctx.db.execute("""
        SELECT min_role FROM core.node_visibility WHERE pool_id = %s AND node_id = %s
    """, (ctx.pool_id, node_id)).fetchone()
    if row and (row[0] is None or not role_allows(ctx.role, row[0])):
        raise missing()
    return row is None


def _apply_creation(ctx, proposal, *, created_by=None, approved_by=None, min_role="GUEST"):
    if not _target_available(ctx, proposal.task.task_node_id):
        return "CONFLICT"
    create_task(ctx, proposal.task, proposal.reason, created_by=created_by, approved_by=approved_by, min_role=min_role)
    return "APPLIED"


def propose_creation(ctx, proposal):
    _validate_plan(ctx, proposal.task)
    available = _target_available(ctx, proposal.task.task_node_id)
    revision, mode = _policy(ctx, "task_creation")
    status = _initial_status(mode) if available else "CONFLICT"
    if status == "APPLIED":
        status = _apply_creation(ctx, proposal, approved_by="policy-applier")
    proposal_id, = ctx.db.execute("""
        INSERT INTO core.task_creation_proposals (pool_id, proposed, status, effective_policy_revision,
            proposed_by, resolved_by) VALUES (%s,%s,%s,%s,%s,%s) RETURNING proposal_id
    """, (ctx.pool_id, Jsonb(proposal.model_dump(mode="json")), status, revision, ctx.actor,
          "policy-applier" if status == "APPLIED" else None)).fetchone()
    _event(ctx, proposal.task.task_node_id, resource_id=proposal_id)
    return s.TaskCreationProposalView(proposal_id=proposal_id, proposed=proposal,
                                      status=status, effective_policy_revision=revision)


def _creation_proposals(ctx, *, proposal_id=None, task_id=None, status=None):
    rows = ctx.db.execute("""
        SELECT p.proposal_id, p.proposed, p.status, p.effective_policy_revision
        FROM core.task_creation_proposals p LEFT JOIN core.node_visibility n
          ON n.pool_id = p.pool_id AND n.node_id = p.proposed->'task'->>'task_node_id'
        WHERE p.pool_id = %s AND p.min_role = ANY(%s) AND (n.node_id IS NULL OR n.min_role = ANY(%s))
          AND (%s::uuid IS NULL OR p.proposal_id = %s)
          AND (%s::text IS NULL OR p.proposed->'task'->>'task_node_id' = %s)
          AND (%s::text IS NULL OR p.status = %s)
        ORDER BY p.created_at, p.proposal_id
    """, (ctx.pool_id, _roles(ctx), _roles(ctx), proposal_id, proposal_id, task_id, task_id, status, status)).fetchall()
    return [s.TaskCreationProposalView(proposal_id=id_, proposed=p, status=state,
                effective_policy_revision=rev) for id_, p, state, rev in rows
            if _plan_visible(ctx, p["task"]["goal_node_ids"], p["task"]["milestone_id"])]


def creation_proposal(ctx, proposal_id):
    items = _creation_proposals(ctx, proposal_id=proposal_id)
    if not items:
        raise missing()
    return items[0]


def creation_list(ctx, query):
    items = _creation_proposals(ctx, task_id=query.task_node_id, status=query.status)
    return ctx.page(items, query, key=lambda item: str(item.proposal_id))


def decide_creation(ctx, proposal_id, decision):
    proposal = creation_proposal(ctx, proposal_id)
    status = _decision(proposal.status, decision.decision)
    if status == "APPLIED":
        proposer, min_role = ctx.db.execute("""
            SELECT proposed_by,min_role FROM core.task_creation_proposals WHERE pool_id = %s AND proposal_id = %s
        """, (ctx.pool_id, proposal_id)).fetchone()
        status = _apply_creation(ctx, proposal.proposed, created_by=proposer, min_role=min_role)
    updated = ctx.db.execute("""
        UPDATE core.task_creation_proposals SET status = %s, resolved_by = %s
        WHERE pool_id = %s AND proposal_id = %s AND status = 'PENDING'
    """, (status, ctx.actor, ctx.pool_id, proposal_id))
    if not updated.rowcount:
        raise _conflict()
    _event(ctx, proposal.proposed.task.task_node_id, resource_id=proposal_id)
    return proposal.model_copy(update={"status": status})


def _milestones(ctx, *, milestone_id=None, task_id=None):
    rows = ctx.db.execute("""
        SELECT m.milestone_id, m.revision, m.title, m.target_date, m.goal_node_ids,
               totals.completed, totals.total
        FROM core.milestones m CROSS JOIN LATERAL (
            SELECT count(*) FILTER (WHERE t.lifecycle = 'DONE') AS completed, count(*) AS total,
                   bool_or(t.task_node_id = %s) AS matches
            FROM core.task_planning_revisions p JOIN core.tasks t
              ON (t.pool_id, t.task_node_id, t.current_planning_revision) =
                 (p.pool_id, p.task_node_id, p.revision)
            JOIN core.node_visibility n ON (n.pool_id, n.node_id) = (t.pool_id, t.task_node_id)
            WHERE (p.pool_id, p.milestone_id) = (m.pool_id, m.milestone_id) AND n.min_role = ANY(%s)
              AND NOT EXISTS (
                  SELECT 1 FROM jsonb_array_elements_text(p.goal_node_ids) ref(id)
                  WHERE NOT EXISTS (SELECT 1 FROM core.node_visibility goal
                      WHERE (goal.pool_id, goal.node_id) = (p.pool_id, ref.id) AND goal.min_role = ANY(%s))
              )
        ) totals
        WHERE m.pool_id = %s AND (%s::uuid IS NULL OR m.milestone_id = %s)
          AND (%s::text IS NULL OR totals.matches)
        ORDER BY m.created_at, m.milestone_id
    """, (task_id, _roles(ctx), _roles(ctx), ctx.pool_id, milestone_id, milestone_id, task_id)).fetchall()
    return [s.MilestoneView(milestone_id=id_, revision=rev, title=title, target_date=target,
                goal_node_ids=goals, completed_tasks=done, total_tasks=count)
            for id_, rev, title, target, goals, done, count in rows if _nodes_visible(ctx, goals)]


def milestone(ctx, milestone_id):
    items = _milestones(ctx, milestone_id=milestone_id)
    if not items:
        raise missing()
    return items[0]


def milestone_list(ctx, query):
    items = _milestones(ctx, task_id=query.task_node_id)
    return ctx.page(items, query, key=lambda item: str(item.milestone_id))


def write_milestone(ctx, command, milestone_id=None):
    if not _nodes_visible(ctx, command.goal_node_ids, active=True):
        raise missing()
    if milestone_id is None:
        milestone_id, = ctx.db.execute("""
            INSERT INTO core.milestones (pool_id, title, target_date, goal_node_ids)
            VALUES (%s,%s,%s,%s) RETURNING milestone_id
        """, (ctx.pool_id, command.title, command.target_date, Jsonb(command.goal_node_ids))).fetchone()
    else:
        milestone(ctx, milestone_id)
        result = ctx.db.execute("""
            UPDATE core.milestones SET revision = revision + 1, title = %s, target_date = %s, goal_node_ids = %s
            WHERE pool_id = %s AND milestone_id = %s AND revision = %s
        """, (command.title, command.target_date, Jsonb(command.goal_node_ids), ctx.pool_id,
              milestone_id, command.expected_revision))
        if not result.rowcount:
            raise _conflict()
    return milestone(ctx, milestone_id)


def authorize_task_replay(ctx, saved):
    read_task(ctx, saved["task_node_id"])
    if not _plan_visible(ctx, saved["goal_node_ids"], saved["milestone_id"]):
        raise missing()


def authorize_requirements_replay(ctx, saved):
    if not _nodes_visible(ctx, [saved["task_node_id"], *saved["binding_node_ids"]]):
        raise missing()


def authorize_milestone_replay(ctx, saved):
    current = milestone(ctx, saved["milestone_id"])
    if not _nodes_visible(ctx, saved["goal_node_ids"]):
        raise missing()
    return {**saved, "completed_tasks": current.completed_tasks, "total_tasks": current.total_tasks}


def authorize_planning_replay(ctx, saved):
    planning_change(ctx, saved["change_id"])


def authorize_creation_replay(ctx, saved):
    creation_proposal(ctx, saved["proposal_id"])
