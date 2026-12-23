"""Pool deletion transitions. The caller holds the pool lock through the transaction."""

from datetime import datetime

from psycopg.errors import CheckViolation, NoDataFound, ObjectNotInPrerequisiteState
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from crewloom_core.api.access import DomainError, missing
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import reservations


def _conflict(message):
    return DomainError(409, s.ErrorCode.REVISION_CONFLICT, message)


def _record(ctx, deletion_id):
    with ctx.db.cursor(row_factory=dict_row) as cur:
        item = cur.execute("""
            SELECT deletion_id,state,external_evidence,retain_until <= clock_timestamp() AS expired
            FROM core.pool_deletions
            WHERE pool_id=%s AND deletion_id=%s
        """, (ctx.pool_id, deletion_id)).fetchone()
    if not item:
        raise missing()
    return item


def _event(ctx, deletion_id):
    revision = ctx.pool_revision + 1
    body = {"event_type": "POOL_DELETION_CHANGED", "resource_id": str(deletion_id), "revision": revision}
    ctx.db.execute("""
        INSERT INTO core.outbox_events(pool_id,pool_revision,event_type,payload)
        VALUES (%s,%s,'POOL_DELETION_CHANGED',%s)
    """, (ctx.pool_id, revision, Jsonb(body)))


def _operations(ctx):
    return [row[0] for row in ctx.db.execute("""
        SELECT operation_id FROM core.merge_operations WHERE pool_id=%s AND state=ANY(%s)
        ORDER BY operation_id
    """, (ctx.pool_id, list(reservations.ACTIVE)))]


def _cancel_unstarted(ctx):
    from crewloom_core.db.tasks import _event as task_event

    cancelled = ctx.db.execute("""
        UPDATE core.verification_runs SET state='CANCELLED', cancelled_at=clock_timestamp(),
            cancelled_by=%s, cancellation_reason='Pool deletion'
        WHERE pool_id=%s AND state IN ('QUEUED','WAITING_EVIDENCE') RETURNING task_node_id,run_id
    """, (ctx.principal, ctx.pool_id))
    for task_id, run_id in cancelled:
        task_event(ctx, task_id, kind="VERIFICATION_CHANGED", resource_id=run_id)
    # An expired lease cannot publish. A live one must finish or expire before retention begins.
    ctx.db.execute("""
        UPDATE core.derived_jobs SET state='FAILED',error='POOL_DELETING',claim_token=NULL,
            locked_until=NULL,completed_at=clock_timestamp()
        WHERE pool_id=%s AND (state IN ('QUEUED','WAITING_APPROVAL')
                             OR (state='RUNNING' AND locked_until<=clock_timestamp()))
    """, (ctx.pool_id,))


def _close_shared_deliveries(ctx):
    ctx.db.execute("""
        WITH closing AS (
            SELECT grant_id FROM core.shared_update_subscriptions
            WHERE destination_pool_id=%s OR source_pool_id=%s
            ORDER BY destination_pool_id,destination_node_id FOR UPDATE
        )
        DELETE FROM core.shared_update_subscriptions sub USING closing
        WHERE sub.grant_id=closing.grant_id
    """, (ctx.pool_id, ctx.pool_id))
    ctx.db.execute("""
        WITH pending AS (
            SELECT d.delivery_id FROM core.shared_update_deliveries d
            JOIN core.change_proposals p ON d.grant_id=p.proposal_id
            JOIN core.proposal_shared_sources s ON s.proposal_id=p.proposal_id
            WHERE d.state='PENDING' AND (p.pool_id=%s OR s.source_pool_id=%s)
            ORDER BY d.delivery_id FOR UPDATE OF d
        )
        UPDATE core.shared_update_deliveries d SET state='SKIPPED',last_error='POOL_DELETING'
        FROM pending WHERE d.delivery_id=pending.delivery_id
    """, (ctx.pool_id, ctx.pool_id))


def _drain(ctx, item):
    _cancel_unstarted(ctx)
    pending, = ctx.db.execute("""
        SELECT EXISTS (SELECT 1 FROM core.verification_runs WHERE pool_id=%s
                       AND state IN ('QUEUED','RUNNING','WAITING_EVIDENCE'))
            OR EXISTS (SELECT 1 FROM core.derived_jobs WHERE pool_id=%s
                       AND state IN ('QUEUED','RUNNING','WAITING_APPROVAL'))
    """, (ctx.pool_id, ctx.pool_id)).fetchone()
    if pending or _operations(ctx):
        state = "WAITING_RECOVERY"
    elif "DRAINED" in item["external_evidence"]:
        state = "RETENTION"
    else:
        state = "DRAINING"
    if item["state"] != state:
        ctx.db.execute("""
            UPDATE core.pool_deletions SET state=%s,
                retain_until=CASE WHEN %s='RETENTION' THEN clock_timestamp()+retention_days * interval '24 hours'
                                  ELSE retain_until END,
                last_error=NULL, updated_at=clock_timestamp() WHERE deletion_id=%s
        """, (state, state, item["deletion_id"]))
        _event(ctx, item["deletion_id"])


def _advance_due(ctx, deletion_id):
    changed = ctx.db.execute("""
        UPDATE core.pool_deletions SET state='PURGING',last_error=NULL,updated_at=clock_timestamp()
        WHERE deletion_id=%s AND state='RETENTION' AND retain_until<=clock_timestamp()
    """, (deletion_id,)).rowcount
    if changed:
        _event(ctx, deletion_id)


def view(ctx, deletion_id):
    item = _record(ctx, deletion_id)
    state = "PURGING" if item["state"] == "RETENTION" and item["expired"] else item["state"]
    actions = {
        "REQUESTED": "Start draining the pool",
        "DRAINING": "Await DRAINED evidence from the deletion coordinator",
        "WAITING_RECOVERY": "Resolve active operations, runs or jobs, then retry",
        "RETENTION": "Wait for the retention period to expire",
        "PURGING": ("Await core content purge" if "ARTIFACTS_PURGED" in item["external_evidence"]
                    else "Await ARTIFACTS_PURGED evidence from the deletion coordinator"),
        "DELETED": "Deletion complete",
        "FAILED": "Retry the failed purge",
    }
    return s.PoolDeletionView(
        deletion_id=deletion_id, state=state, next_action=actions[state],
        retryable=state in ("WAITING_RECOVERY", "FAILED"),
        blocking_operation_ids=_operations(ctx) if state == "WAITING_RECOVERY" else [],
    )


def create(ctx, payload):
    if ctx.lifecycle != "ACTIVE":
        raise DomainError(409, s.ErrorCode.POOL_DELETING, "Pool deletion has already been requested")
    if payload.expected_pool_revision != ctx.pool_revision:
        raise _conflict("Confirm the current pool revision before requesting deletion")
    project, = ctx.db.execute("SELECT project_id FROM core.knowledge_pools WHERE pool_id=%s", (ctx.pool_id,)).fetchone()
    if payload.confirmation_project_id != project:
        raise _conflict("Project confirmation does not match")
    deletion_id, = ctx.db.execute("""
        INSERT INTO core.pool_deletions(pool_id,state,retention_days,requested_by,reason)
        VALUES (%s,'REQUESTED',%s,%s,%s) RETURNING deletion_id
    """, (ctx.pool_id, payload.retention_days, ctx.actor, payload.reason)).fetchone()
    ctx.db.execute("UPDATE core.knowledge_pools SET lifecycle='DELETING' WHERE pool_id=%s", (ctx.pool_id,))
    _close_shared_deliveries(ctx)
    _drain(ctx, _record(ctx, deletion_id))
    return view(ctx, deletion_id)


def retry(ctx, deletion_id):
    item = _record(ctx, deletion_id)
    if item["state"] in ("WAITING_RECOVERY", "DRAINING"):
        _drain(ctx, item)
    elif item["state"] == "FAILED":
        if not item["expired"] or "ARTIFACTS_PURGED" not in item["external_evidence"]:
            raise _conflict("The failed purge does not have the required evidence")
        ctx.db.execute("""
            UPDATE core.pool_deletions SET state='PURGING',last_error=NULL,updated_at=clock_timestamp()
            WHERE deletion_id=%s
        """, (deletion_id,))
        _event(ctx, deletion_id)
    elif item["state"] != "RETENTION" or not item["expired"]:
        raise _conflict("Deletion is not awaiting retry")
    _advance_due(ctx, deletion_id)
    return view(ctx, deletion_id)


def check_receipt(ctx, deletion_id, payload):
    item = _record(ctx, deletion_id)
    for stage, receipt in item["external_evidence"].items():
        if stage == payload.stage or receipt["receipt_id"] == payload.receipt_id:
            if not (stage == payload.stage and receipt["receipt_id"] == payload.receipt_id
                    and datetime.fromisoformat(receipt["observed_at"]) == payload.observed_at
                    and receipt["principal"] == ctx.service_identity):
                raise DomainError(409, s.ErrorCode.RESULT_CONFLICT, "Deletion receipt conflicts with recorded evidence")
            return True
    return False


def evidence(ctx, deletion_id, payload):
    _advance_due(ctx, deletion_id)
    try:
        added, = ctx.db.execute("""
            SELECT core.record_deletion_receipt(%s,%s,%s,%s,%s,%s)
        """, (ctx.pool_id, deletion_id, payload.stage, payload.receipt_id,
              ctx.service_identity, payload.observed_at)).fetchone()
    except CheckViolation:
        raise DomainError(409, s.ErrorCode.RESULT_CONFLICT, "Deletion receipt conflicts with recorded evidence") from None
    except ObjectNotInPrerequisiteState:
        raise _conflict("Cannot accept this evidence in the current deletion stage") from None
    except NoDataFound:
        raise missing() from None
    if added:
        if payload.stage == "DRAINED":
            _drain(ctx, _record(ctx, deletion_id))
            _advance_due(ctx, deletion_id)
        else:
            _event(ctx, deletion_id)
    return view(ctx, deletion_id)
