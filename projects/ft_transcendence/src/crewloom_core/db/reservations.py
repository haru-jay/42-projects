"""Protect only the tasks and binding nodes used by a live branch reservation."""

from crewloom_core.api.access import DomainError
from crewloom_core.contracts import shared_schemas as s

ACTIVE = ("PREPARED", "EXECUTING", "CANCEL_REQUESTED", "RECONCILING")


def task_reserved(ctx, task_id):
    return (
        ctx.db.execute(
            """
        SELECT 1 FROM core.merge_operations WHERE pool_id=%s AND task_node_id=%s AND state=ANY(%s) LIMIT 1
    """,
            (ctx.pool_id, task_id, list(ACTIVE)),
        ).fetchone()
        is not None
    )


def node_reserved(ctx, node_id):
    return (
        ctx.db.execute(
            """
        SELECT 1 FROM core.merge_operation_bindings b JOIN core.merge_operations o USING (pool_id,operation_id)
        WHERE b.pool_id=%s AND b.node_id=%s AND o.state=ANY(%s) LIMIT 1
    """,
            (ctx.pool_id, node_id, list(ACTIVE)),
        ).fetchone()
        is not None
    )


def busy():
    return DomainError(
        409, s.ErrorCode.INTEGRATION_BUSY, "An integration is using this resource", retryable=True
    )


def require_task_unreserved(ctx, task_id):
    if task_reserved(ctx, task_id):
        raise busy()


def cancel_obsolete_runs(ctx):
    from crewloom_core.db.tasks import _event

    cancelled = ctx.db.execute(
        """
        UPDATE core.verification_runs r
        SET state='CANCELLED', cancelled_at=now(), cancelled_by=%s,
            cancellation_reason='Verification plan, suite approval, or requester membership changed'
        WHERE r.pool_id=%s AND r.state IN ('QUEUED','RUNNING','WAITING_EVIDENCE') AND (
            NOT EXISTS (SELECT 1 FROM core.task_approved_plans p
                WHERE (p.pool_id,p.task_node_id,p.plan_id)=(r.pool_id,r.task_node_id,r.plan_id))
            OR NOT EXISTS (SELECT 1 FROM core.actor_snapshots a
                WHERE a.pool_id=r.pool_id AND a.user_id=r.requested_by AND a.is_active
                  AND a.membership_revision=r.requested_membership_revision)
            OR EXISTS (SELECT 1 FROM core.verification_plan_checks c JOIN core.test_suite_status s
                USING (pool_id,suite_version_id) WHERE c.pool_id=r.pool_id AND c.plan_id=r.plan_id
                  AND s.state <> 'APPROVED'))
        RETURNING r.task_node_id,r.run_id
    """,
        (ctx.principal, ctx.pool_id),
    ).fetchall()
    for task_id, run_id in cancelled:
        _event(ctx, task_id, kind="VERIFICATION_CHANGED", resource_id=run_id)


def invalidate_operations(ctx, *, review_id=None):
    from crewloom_core.db import merges

    rows = ctx.db.execute(
        """
        SELECT operation_id,state FROM core.merge_operations WHERE pool_id=%s
            AND state IN ('PREPARED','EXECUTING') AND invalidation_code IS NULL
            AND (%s::uuid IS NULL OR review_id=%s)
    """,
        (ctx.pool_id, review_id, review_id),
    ).fetchall()
    for operation_id, state in rows:
        try:
            merges.recheck_operation(ctx, operation_id)
        except DomainError as exc:
            if exc.status not in (403, 404, 409):
                raise
            next_state = "CANCEL_REQUESTED" if state == "EXECUTING" else state
            ctx.db.execute(
                """
                UPDATE core.merge_operations SET invalidation_code=%s,state=%s WHERE operation_id=%s
            """,
                (exc.code.value, next_state, operation_id),
            )
            merges._event(ctx, operation_id, next_state)


def release_proposals(ctx, operation_id):
    from crewloom_core.db import knowledge

    # Another branch may still pin this same node. Recheck the base before reopening the review.
    rows = ctx.db.execute(
        """
        UPDATE core.change_proposals p SET status=CASE WHEN n.current_revision=p.base_revision
            THEN 'PENDING' ELSE 'CONFLICT' END
        FROM core.knowledge_nodes n, core.merge_operation_bindings released
        WHERE (n.pool_id,n.node_id)=(p.pool_id,p.target_node_id)
          AND (released.pool_id,released.node_id)=(p.pool_id,p.target_node_id)
          AND released.operation_id=%s AND p.pool_id=%s AND p.status='WAITING_INTEGRATION'
          AND NOT EXISTS (SELECT 1 FROM core.merge_operation_bindings b
            JOIN core.merge_operations o USING (pool_id,operation_id)
            WHERE (b.pool_id,b.node_id)=(n.pool_id,n.node_id) AND o.state=ANY(%s))
        RETURNING p.target_node_id,p.proposal_id
    """,
        (operation_id, ctx.pool_id, list(ACTIVE)),
    ).fetchall()
    for node_id, proposal_id in rows:
        knowledge._event(ctx, node_id, proposal_id=proposal_id)
