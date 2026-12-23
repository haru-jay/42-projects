"""Human review rounds, immutable decisions and current candidate eligibility."""

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from crewloom_core.api.access import DomainError, forbidden, missing
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import runs
from crewloom_core.db.knowledge import conflict
from crewloom_core.db.packs import pack_status
from crewloom_core.db.reservations import invalidate_operations, require_task_unreserved
from crewloom_core.db.tasks import _event, _nodes_visible
from crewloom_core.db.verification import read_plan


_DECISIONS = {"APPROVE": "APPROVED", "REQUEST_CHANGES": "CHANGES_REQUESTED", "REVOKE": "REVOKED"}
_HIDDEN = {403, 404}


def decision_transition(current, decision):
    allowed = {"PENDING": {"APPROVE", "REQUEST_CHANGES"}, "APPROVED": {"REVOKE"}}
    if decision not in allowed.get(current, ()):
        raise conflict("This decision requires a different review round")


def _policy(ctx):
    return ctx.db.execute(
        """
        SELECT revision FROM core.pool_policy_revisions WHERE pool_id=%s ORDER BY revision DESC LIMIT 1
    """,
        (ctx.pool_id,),
    ).fetchone()[0]


def _scope(run, policy_revision):
    request = run.request
    return dict(
        repository_id=request.repository_id,
        target_branch=request.target_branch,
        task_node_id=request.task_node_id,
        source_commit_sha=request.source_commit_sha,
        review_base_commit_sha=request.review_base_commit_sha,
        binding_manifest_hash=run.binding_manifest_hash,
        plan_hash=run.plan_hash,
        review_policy_revision=policy_revision,
    )


def _row(ctx, review_id):
    with ctx.db.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute(
            """
            SELECT review_id,task_node_id,verification_id,review_round,created_by,change_scope_hash,approval_scope
            FROM core.review_packages WHERE pool_id=%s AND review_id=%s
        """,
            (ctx.pool_id, review_id),
        ).fetchone()
    if row is None:
        raise missing()
    return row


def _decisions(ctx, review_id):
    with ctx.db.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute(
            """
            SELECT decision_revision,decision,actor,comment,decided_at FROM core.review_decisions
            WHERE review_id=%s ORDER BY decision_revision
        """,
            (review_id,),
        ).fetchall()
    return [s.ReviewDecisionView(**row) for row in rows]


def _actor(ctx):
    return ctx.db.execute(
        """
        SELECT jsonb_build_object('user_id',user_id,'display_name',display_name,'role',role,
               'domain_label',domain_label,'is_active',is_active)
        FROM core.actor_snapshots WHERE pool_id=%s AND user_id=%s AND is_active
    """,
        (ctx.pool_id, ctx.actor),
    ).fetchone()[0]


def _state(ctx, row):
    return ctx.db.execute(
        """
        SELECT t.active_run_id,t.active_change_scope_hash,t.lifecycle,
          (SELECT max(r.review_round) FROM core.review_packages r WHERE
           (r.pool_id,r.task_node_id)=(t.pool_id,t.task_node_id))
        FROM core.tasks t WHERE pool_id=%s AND task_node_id=%s
    """,
        (ctx.pool_id, row["task_node_id"]),
    ).fetchone()


def _original(ctx, row):
    stamp = runs.stamp_by_id(ctx, row["verification_id"])
    run, authors = runs.read_review_target(ctx, stamp.run_id)
    return stamp, run, authors


def _scope_problems(ctx, row, original, state):
    _, scope, lifecycle, latest_round = state
    problems = []
    if lifecycle in ("ARCHIVED", "DONE"):
        problems.append("TASK_CLOSED")
    if latest_round != row["review_round"]:
        problems.append("SUPERSEDED_ROUND")
    if scope != row["change_scope_hash"] or _scope(original, _policy(ctx)) != row["approval_scope"]:
        problems.append("APPROVAL_SCOPE_CHANGED")
    plan = read_plan(ctx, original.request.plan_id)
    if plan.state != "APPROVED" or plan.missing_requirements:
        problems.append("PLAN_NOT_READY")
    try:
        requester = ctx.as_user(original.requested_by, minimum="DEVELOPER")
        if not pack_status(requester, original.request.context_pack_id).binding_current:
            problems.append("MANIFEST_CHANGED")
    except DomainError as exc:
        if exc.status not in _HIDDEN:
            raise
        problems.append("REQUESTER_ACCESS_CHANGED")
    return problems


def _approval_problems(ctx, row, original, authors, decisions, state):
    reasons = _scope_problems(ctx, row, original, state)
    if not decisions or decisions[-1].decision != "APPROVE":
        reasons.append("HUMAN_APPROVAL_REQUIRED")
    else:
        reviewer_id = decisions[-1].actor.user_id
        try:
            reviewer = ctx.as_user(reviewer_id, minimum="REVIEWER")
            runs.stamp_by_id(reviewer, row["verification_id"])
            if not authors or reviewer_id in authors:
                reasons.append("INDEPENDENT_REVIEWER_REQUIRED")
        except DomainError as exc:
            if exc.status not in _HIDDEN:
                raise
            reasons.append("REVIEWER_ACCESS_CHANGED")
    return reasons


def _candidate_reviewer_problems(ctx, reviewer_id, run_id):
    try:
        reviewer = ctx.as_user(reviewer_id, minimum="REVIEWER")
        authors = runs.source_authors(reviewer, run_id)
    except DomainError as exc:
        if exc.status not in _HIDDEN:
            raise
        return ["REVIEWER_ACCESS_CHANGED"]
    return ["INDEPENDENT_REVIEWER_REQUIRED"] if not authors or reviewer_id in authors else []


def revalidation_source(ctx, review_id, *, candidate_run_id=None):
    row = _row(ctx, review_id)
    if ctx.service_identity:
        ctx.require_repository(row["approval_scope"]["repository_id"])
        ctx = ctx.as_user(row["created_by"])
    _, original, authors = _original(ctx, row)
    decisions = _decisions(ctx, review_id)
    reasons = _approval_problems(ctx, row, original, authors, decisions, _state(ctx, row))
    if not reasons and candidate_run_id:
        reasons.extend(_candidate_reviewer_problems(ctx, decisions[-1].actor.user_id, candidate_run_id))
    return original, not reasons


def _comment_location_visible(ctx, body, changed_paths):
    node = body.get("node_id")
    path = body.get("file_path")
    return (not node or _nodes_visible(ctx, [node], active=True)) and (not path or path in changed_paths)


def _comments(ctx, review_id, run_id):
    rows = ctx.db.execute(
        """
        SELECT comment_id,location_and_body,author,created_at FROM core.review_comments
        WHERE review_id=%s ORDER BY created_at,comment_id
    """,
        (review_id,),
    ).fetchall()
    binding = runs.candidate_binding(ctx, run_id) if rows else None
    paths = set(binding.changed_paths) if binding else set()
    return [
        s.ReviewCommentView(**body, comment_id=id_, author=author, created_at=at)
        for id_, body, author, at in rows
        if _comment_location_visible(ctx, body, paths)
    ]


def read_review(ctx, review_id):
    ctx.require_resource(review_id)
    row = _row(ctx, review_id)
    if ctx.service_identity:
        ctx.require_repository(row["approval_scope"]["repository_id"])
        ctx = ctx.as_user(row["created_by"])
    stamp, original, authors = _original(ctx, row)
    decisions = _decisions(ctx, review_id)
    state = _state(ctx, row)
    reasons = _approval_problems(ctx, row, original, authors, decisions, state)
    valid = not reasons
    active_id = state[0]
    latest = None
    if active_id == stamp.run_id:
        latest = stamp
    elif active_id:
        active = runs.read_run(ctx, active_id)
        related = (
            active.request.revalidate_review_id == row["review_id"]
            and active.request.repository_id == stamp.repository_id
        )
        if related and active.status == "COMPLETED":
            latest = runs.read_stamp(ctx, active_id)
        assessment = active.reuse_assessment
        if not related or (
            latest
            and (
                not assessment or assessment.review_id != row["review_id"] or assessment.verdict != "REUSABLE"
            )
        ):
            reasons.append("REAPPROVAL_REQUIRED")
        elif not latest:
            reasons.append("CANDIDATE_VERIFICATION_REQUIRED")
    if latest:
        consumed = ctx.db.execute(
            """
            SELECT 1 FROM core.merge_operations WHERE pool_id=%s AND verification_id=%s
                AND writer_principal IS NOT NULL AND state IN ('ABORTED','COMMITTED') LIMIT 1
        """,
            (ctx.pool_id, latest.verification_id),
        ).fetchone()
        if consumed:
            reasons.append("FRESH_VERIFICATION_REQUIRED")
        try:
            if valid and latest.run_id != stamp.run_id:
                reasons.extend(_candidate_reviewer_problems(ctx, decisions[-1].actor.user_id, latest.run_id))
            plan = runs.ensure_current(ctx, latest.run_id)
            runs.ensure_environment(ctx, latest, plan)
            from crewloom_core.db.merges import check_verified_branch

            check_verified_branch(ctx, latest)
        except DomainError as exc:
            if exc.status not in (403, 404, 409):
                raise
            reasons.append(exc.code.value)
    elif not reasons:
        reasons.append("CANDIDATE_VERIFICATION_REQUIRED")
    from crewloom_core.db.analysis import latest_explanation

    return s.ReviewPackageView(
        review_id=row["review_id"],
        source_author_user_ids=authors,
        pool_id=ctx.pool_id,
        task_node_id=row["task_node_id"],
        review_round=row["review_round"],
        change_scope_hash=row["change_scope_hash"],
        original_verification_stamp=stamp,
        latest_candidate_stamp=latest,
        decision=_DECISIONS[decisions[-1].decision] if decisions else "PENDING",
        decisions=decisions,
        comments=_comments(ctx, review_id, stamp.run_id),
        approval_valid=valid,
        integration_ready=bool(latest and not reasons),
        invalidation_reasons=list(dict.fromkeys(reasons)),
        explanation=latest_explanation(ctx, row["review_id"], (latest or stamp).verification_id),
    )


def create(ctx, payload):
    stamp = runs.stamp_by_id(ctx, payload.verification_id)
    if stamp.task_node_id != payload.task_node_id:
        raise missing()
    require_task_unreserved(ctx, stamp.task_node_id)
    runs.ensure_current(ctx, stamp.run_id)
    run = runs.read_run(ctx, stamp.run_id)
    active_id, scope, lifecycle, last_round = _state(ctx, {"task_node_id": payload.task_node_id})
    approval_scope = _scope(run, _policy(ctx))
    if (
        active_id != stamp.run_id
        or scope != stamp.change_scope_hash
        or lifecycle in ("DONE", "ARCHIVED")
        or s.canonical_hash(approval_scope) != stamp.change_scope_hash
    ):
        raise conflict("The verification stamp is obsolete")
    (review_id,) = ctx.db.execute(
        """
        INSERT INTO core.review_packages(pool_id,task_node_id,verification_id,review_round,created_by,
            change_scope_hash,approval_scope) VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING review_id
    """,
        (
            ctx.pool_id,
            payload.task_node_id,
            stamp.verification_id,
            (last_round or 0) + 1,
            ctx.actor,
            stamp.change_scope_hash,
            Jsonb(approval_scope),
        ),
    ).fetchone()
    _event(ctx, payload.task_node_id, kind="REVIEW_CHANGED", resource_id=review_id)
    return read_review(ctx, review_id)


def decide(ctx, review_id, payload):
    review = read_review(ctx, review_id)
    decision_transition(review.decision, payload.decision)
    if payload.decision in {"APPROVE", "REQUEST_CHANGES"}:
        stamp = review.original_verification_stamp
        if (
            set(review.invalidation_reasons)
            - {"HUMAN_APPROVAL_REQUIRED", "TARGET_MOVED", "CAPABILITY_UNAVAILABLE"}
            or review.latest_candidate_stamp != stamp
        ):
            raise DomainError(409, s.ErrorCode.REAPPROVAL_REQUIRED, "A current review round is required")
        if ctx.actor in review.source_author_user_ids:
            raise forbidden()
    ctx.db.execute(
        """
        INSERT INTO core.review_decisions(review_id,decision_revision,decision,actor,comment)
        VALUES (%s,%s,%s,%s,%s)
    """,
        (review_id, len(review.decisions) + 1, payload.decision, Jsonb(_actor(ctx)), payload.comment),
    )
    if payload.decision != "APPROVE":
        invalidate_operations(ctx, review_id=review_id)
    _event(ctx, review.task_node_id, kind="REVIEW_CHANGED", resource_id=review_id)
    return read_review(ctx, review_id)


def comment(ctx, review_id, payload):
    review = read_review(ctx, review_id)
    binding = runs.candidate_binding(ctx, review.original_verification_stamp.run_id)
    if not _comment_location_visible(
        ctx, payload.model_dump(), set(binding.changed_paths) if binding else set()
    ):
        raise missing()
    if not payload.body.strip() or (payload.line and not payload.file_path):
        raise DomainError(
            422, s.ErrorCode.VALIDATION_ERROR, "A comment requires text and file lines require a path"
        )
    actor = _actor(ctx)
    comment_id, at = ctx.db.execute(
        """
        INSERT INTO core.review_comments(review_id,location_and_body,author) VALUES (%s,%s,%s)
        RETURNING comment_id,created_at
    """,
        (review_id, Jsonb(payload.model_dump(mode="json")), Jsonb(actor)),
    ).fetchone()
    _event(ctx, review.task_node_id, kind="REVIEW_CHANGED", resource_id=review_id)
    return s.ReviewCommentView(**payload.model_dump(), comment_id=comment_id, created_at=at, author=actor)


def authorize_replay(ctx, saved):
    current = read_review(ctx, saved["review_id"])
    visible_comments = {str(comment.comment_id) for comment in current.comments}
    if any(comment["comment_id"] not in visible_comments for comment in saved["comments"]):
        raise missing()
    latest = saved.get("latest_candidate_stamp")
    if latest:
        runs.stamp_by_id(ctx, latest["verification_id"])
    if saved.get("explanation"):
        from crewloom_core.db.analysis import read_explanation
        read_explanation(ctx, saved["explanation"]["explanation_id"])
    return saved | {"source_author_user_ids": current.source_author_user_ids}


def list_reviews(ctx, query):
    rows = ctx.db.execute(
        """
        SELECT review_id FROM core.review_packages WHERE pool_id=%s AND (%s::text IS NULL OR task_node_id=%s)
        ORDER BY created_at,review_id
    """,
        (ctx.pool_id, query.task_node_id, query.task_node_id),
    ).fetchall()
    visible = []
    for (review_id,) in rows:
        try:
            package = read_review(ctx, review_id)
        except DomainError as exc:
            if exc.status not in _HIDDEN:
                raise
            continue
        if query.status is None or package.decision == query.status:
            visible.append(package)
    return ctx.page(visible, query, key=lambda review: review.review_id)
