"""Immutable test suite versions, verification plans and reviewer decisions."""
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from crewloom_core.api.access import DomainError, forbidden, missing
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db.knowledge import conflict
from crewloom_core.db import reservations
from crewloom_core.db.packs import binding_manifest, binding_nodes, task_requirements
from crewloom_core.db.tasks import _nodes_visible


def _check_transition(state, decision, *, reapproval=False):
    allowed = {"DRAFT": {"APPROVE", "REJECT"}, "APPROVED": {"REVOKE"}, "RETIRED": set()}
    if reapproval and state == "APPROVED" and decision == "APPROVE":
        return
    if decision not in allowed[state]:
        raise conflict("Decision is incompatible with the current state")


_SUITE_FIELDS = "suite_version_id, definition, definition_hash, state, submitted_by, approved_by, approved_at"


def _check_commit(ctx, definition, *, promoting=False):
    row = ctx.db.execute("""
        SELECT object_format, state FROM core.repositories WHERE pool_id=%s AND repository_id=%s
    """, (ctx.pool_id, definition.repository_id)).fetchone()
    if row is None:
        raise missing()
    object_format, state = row
    if state == "ARCHIVED":
        raise conflict("Repository is archived")
    if promoting and object_format is None:
        raise conflict("Repository object format has not been verified")
    if object_format and len(definition.commit_sha) != {"sha1": 40, "sha256": 64}[object_format]:
        raise DomainError(422, s.ErrorCode.VALIDATION_ERROR, "Commit does not match repository object format")


def read_suite(ctx, suite_id):
    with ctx.db.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute(f"""
            SELECT {_SUITE_FIELDS} FROM core.test_suite_status WHERE pool_id=%s AND suite_version_id=%s
        """, (ctx.pool_id, suite_id)).fetchone()
    if row is None:
        raise missing()
    return s.TestSuiteView.model_validate(row)


def list_suites(ctx, query):
    with ctx.db.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute(f"""
            SELECT {_SUITE_FIELDS} FROM core.test_suite_status
            WHERE pool_id=%s AND (%s::text IS NULL OR state=%s) ORDER BY suite_version_id
        """, (ctx.pool_id, query.status, query.status)).fetchall()
    return ctx.page((s.TestSuiteView.model_validate(row) for row in rows), query, key=lambda s: s.suite_version_id)


def protected_digests(ctx, query):
    rows = ctx.db.execute("""
        SELECT DISTINCT definition->>'environment_digest' AS digest FROM core.test_suite_status
        WHERE pool_id=%s AND state='APPROVED' ORDER BY digest
    """, (ctx.pool_id,))
    page = ctx.page((digest for digest, in rows), query, key=str)
    return page | {"page_complete": not page["has_more"]}


def create_suite(ctx, payload):
    if not payload.entrypoint[0].strip() or any(not path.strip() for path in payload.paths):
        raise DomainError(422, s.ErrorCode.VALIDATION_ERROR, "Suite must specify test paths and an executable")
    _check_commit(ctx, payload)
    definition = payload.model_dump(mode="json")
    suite_id, = ctx.db.execute("""
        INSERT INTO core.test_suite_versions (pool_id, repository_id, definition, definition_hash, submitted_by)
        VALUES (%s,%s,%s,%s,%s) RETURNING suite_version_id
    """, (ctx.pool_id, payload.repository_id, Jsonb(definition), s.canonical_hash(definition), ctx.actor)).fetchone()
    return read_suite(ctx, suite_id)


def decide_suite(ctx, suite_id, payload):
    suite = read_suite(ctx, suite_id)
    _check_transition(suite.state, payload.decision)
    if payload.decision == "APPROVE":
        if suite.submitted_by == ctx.actor:
            raise forbidden()
        _check_commit(ctx, suite.definition, promoting=True)
    ctx.db.execute("""
        INSERT INTO core.test_suite_decisions (suite_version_id, decision_revision, decision, actor_id, comment)
        SELECT suite_version_id, decision_revision+1, %s, %s, %s FROM core.test_suite_status
        WHERE pool_id=%s AND suite_version_id=%s
    """, (payload.decision, ctx.actor, payload.comment, ctx.pool_id, suite_id))
    if payload.decision == "REVOKE":
        reservations.cancel_obsolete_runs(ctx)
        reservations.invalidate_operations(ctx)
    return read_suite(ctx, suite_id)


def _plan_context(ctx, definition):
    task_id = definition.task_node_id
    revision, state = task_requirements(ctx, task_id)
    mapped = {(c.node_id, c.criterion_id) for c in definition.checks if c.node_id is not None}
    if not _nodes_visible(ctx, list({node_id for node_id, _ in mapped}), active=True):
        raise missing()
    nodes = binding_nodes(ctx, task_id, revision)
    manifest = binding_manifest(ctx.pool_id, task_id, revision, {key: node[1] for key, node in nodes.items()})
    criteria = {(key, c.criterion_id) for key, (_, _, content) in nodes.items() for c in content.acceptance_criteria}
    suite_ids = {c.suite_version_id for c in definition.checks if c.evidence_kind == "AUTOMATED"}
    suites = dict(ctx.db.execute("""
        SELECT suite_version_id,state FROM core.test_suite_status WHERE pool_id=%s AND suite_version_id=ANY(%s)
    """, (ctx.pool_id, list(suite_ids))).fetchall())
    if suite_ids != suites.keys():
        raise missing()
    problems = []
    if state != "APPROVED":
        problems.append("REQUIREMENTS_DRAFT")
    if not definition.checks:
        problems.append("NO_CHECKS")
    if criteria - mapped:
        problems.append("UNCOVERED_CRITERIA")
    if mapped - criteria:
        problems.append("UNKNOWN_CRITERIA")
    if definition.work_kind == "CODE" and not suite_ids:
        problems.append("CODE_REQUIRES_AUTOMATED_CHECK")
    if definition.work_kind == "DOCUMENTATION":
        if not definition.document_path_allowlist or not all(p.strip() for p in definition.document_path_allowlist):
            problems.append("DOCUMENT_PATHS_REQUIRED")
        task_kind, = ctx.db.execute("SELECT work_kind FROM core.tasks WHERE pool_id=%s AND task_node_id=%s",
                                    (ctx.pool_id, task_id)).fetchone()
        if task_kind == "CODE":
            problems.append("CODE_PLAN_REQUIRED")
    if any(state != "APPROVED" for state in suites.values()):
        problems.append("SUITE_NOT_APPROVED")
    if not criteria and not definition.reason.strip():
        problems.append("REASON_REQUIRED")
    if any(not c.instruction.strip() for c in definition.checks):
        problems.append("CHECK_INSTRUCTION_REQUIRED")
    return s.canonical_hash(manifest), problems


def _plan_row(ctx, plan_id):
    with ctx.db.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute("""
            SELECT plan_id, definition, plan_hash, state, approved_by, approved_binding_manifest_hash
            FROM core.verification_plan_status WHERE pool_id=%s AND plan_id=%s
        """, (ctx.pool_id, plan_id)).fetchone()
    if row is None:
        raise missing()
    return row


def _plan_view(ctx, row):
    definition = s.VerificationPlanCreateRequest.model_validate(row["definition"])
    manifest, problems = _plan_context(ctx, definition)
    if row["state"] == "APPROVED" and row["approved_binding_manifest_hash"] != manifest:
        problems.append("PLAN_APPROVED_FOR_DIFFERENT_MANIFEST")
    return s.VerificationPlanView(**row, missing_requirements=problems), manifest


def read_plan(ctx, plan_id):
    view, _ = _plan_view(ctx, _plan_row(ctx, plan_id))
    return view


def list_plans(ctx, query):
    with ctx.db.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute("""
            SELECT plan_id, definition, plan_hash, state, approved_by, approved_binding_manifest_hash
            FROM core.verification_plan_status WHERE pool_id=%s
                AND (%s::text IS NULL OR task_node_id=%s) AND (%s::text IS NULL OR state=%s)
            ORDER BY plan_id
        """, (ctx.pool_id, query.task_node_id, query.task_node_id, query.status, query.status)).fetchall()
    items = []
    for row in rows:
        try:
            view, _ = _plan_view(ctx, row)
        except DomainError as exc:
            if exc.code not in (s.ErrorCode.NOT_FOUND, s.ErrorCode.REQUIRED_CONTEXT_FORBIDDEN):
                raise
            continue
        items.append(view)
    return ctx.page(items, query, key=lambda p: p.plan_id)


def create_plan(ctx, payload):
    _, problems = _plan_context(ctx, payload)
    definition = payload.model_dump(mode="json")
    digest = s.canonical_hash(definition | {
        "checks": sorted(definition["checks"], key=lambda c: c["check_id"]),
        "document_path_allowlist": sorted(payload.document_path_allowlist),
    })
    plan_id, = ctx.db.execute("""
        INSERT INTO core.verification_plans (pool_id, task_node_id, definition, plan_hash, created_by)
        VALUES (%s,%s,%s,%s,%s) RETURNING plan_id
    """, (ctx.pool_id, payload.task_node_id, Jsonb(definition), digest, ctx.actor)).fetchone()
    with ctx.db.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO core.verification_plan_checks
                (pool_id, plan_id, check_id, evidence_kind, suite_version_id, node_id, criterion_id, definition)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
        """, [(ctx.pool_id, plan_id, c.check_id, c.evidence_kind, c.suite_version_id,
               c.node_id, c.criterion_id, Jsonb(c.model_dump(mode="json"))) for c in payload.checks])
    return s.VerificationPlanView(plan_id=plan_id, definition=payload, plan_hash=digest,
                                  state="DRAFT", missing_requirements=problems)


def _record_plan_decision(ctx, plan_id, decision, comment, manifest=None):
    ctx.db.execute("""
        INSERT INTO core.verification_plan_decisions
            (plan_id, decision_revision, decision, actor_id, comment, approved_binding_manifest_hash)
        SELECT plan_id, decision_revision+1, %s, %s, %s, %s FROM core.verification_plan_status
        WHERE pool_id=%s AND plan_id=%s
    """, (decision, ctx.actor, comment, manifest, ctx.pool_id, plan_id))


def decide_plan(ctx, plan_id, payload):
    row = _plan_row(ctx, plan_id)
    plan, manifest = _plan_view(ctx, row)
    task = (ctx.pool_id, plan.definition.task_node_id)
    stale = plan.state == "APPROVED" and plan.approved_binding_manifest_hash != manifest
    _check_transition(plan.state, payload.decision, reapproval=stale)
    if payload.decision == "APPROVE":
        blockers = [p for p in plan.missing_requirements if p != "PLAN_APPROVED_FOR_DIFFERENT_MANIFEST"]
        reservations.require_task_unreserved(ctx, plan.definition.task_node_id)
        if blockers:
            raise DomainError(409, s.ErrorCode.PLAN_NOT_READY, ", ".join(blockers))
        previous = ctx.db.execute("""
            SELECT plan_id FROM core.task_approved_plans WHERE pool_id=%s AND task_node_id=%s
        """, task).fetchone()
        if previous and previous[0] != plan_id:
            _record_plan_decision(ctx, previous[0], "REVOKE", "Replaced by approved plan")
        ctx.db.execute("""
            INSERT INTO core.task_approved_plans (pool_id, task_node_id, plan_id) VALUES (%s,%s,%s)
            ON CONFLICT (pool_id, task_node_id) DO UPDATE SET plan_id=EXCLUDED.plan_id
        """, (*task, plan_id))
    elif payload.decision == "REVOKE":
        ctx.db.execute("DELETE FROM core.task_approved_plans WHERE pool_id=%s AND task_node_id=%s AND plan_id=%s",
                       (*task, plan_id))
    _record_plan_decision(ctx, plan_id, payload.decision, payload.comment, manifest if payload.decision == "APPROVE" else None)
    if payload.decision in ("APPROVE", "REVOKE"):
        reservations.cancel_obsolete_runs(ctx)
    if payload.decision == "REVOKE":
        reservations.invalidate_operations(ctx)
    return read_plan(ctx, plan_id)
