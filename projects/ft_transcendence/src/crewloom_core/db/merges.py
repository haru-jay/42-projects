"""Durable reservations for an external compare-and-swap writer."""

import json

from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from crewloom_core import artifact_service
from crewloom_core.api.access import DomainError, forbidden, missing
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import reservations, tasks

ACTIVE_STATES = reservations.ACTIVE
IDENTITY = (
    "operation_id",
    "repository_id",
    "target_branch",
    "fence_token",
    "expected_target_head_sha",
    "candidate_commit_sha",
)
JOURNAL_FIELDS = (
    "connector_receipt_id",
    "writer_state",
    "operation_outcome",
    "candidate_is_ancestor",
    "observed_target_head_sha",
)


def conflict(code=s.ErrorCode.REVISION_CONFLICT, message="Operation state has changed"):
    return DomainError(409, code, message)


def row(ctx, query, args):
    with ctx.db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(query, args).fetchone()


def _event(ctx, op, state, kind="MERGE_CHANGED"):
    data = s.IntegrationEventData(event_type=kind, operation_id=op, state=state)
    ctx.db.execute(
        """INSERT INTO core.outbox_events(pool_id,pool_revision,event_type,payload)
                      VALUES (%s,%s,%s,%s)""",
        (ctx.pool_id, ctx.pool_revision + 1, kind, Jsonb(data.model_dump(mode="json"))),
    )


def operation(ctx, op_id):
    op = row(
        ctx, "SELECT * FROM core.merge_operations WHERE pool_id=%s AND operation_id=%s", (ctx.pool_id, op_id)
    )
    if not op:
        raise missing()
    if ctx.service_identity:
        ctx.require_repository(op["repository_id"])
        ctx.require_resource(op["review_id"])
    else:
        from crewloom_core.db import reviews

        reviews.read_review(ctx, op["review_id"])
    return op


def _view(ctx, op):
    blocked = []
    if op["state"] in ACTIVE_STATES:
        blocked = [
            n
            for (n,) in ctx.db.execute(
                """SELECT node_id FROM core.merge_operation_bindings
                         WHERE operation_id=%s ORDER BY node_id""",
                (op["operation_id"],),
            )
        ]
    recovery = ctx.db.execute(
        """SELECT recovery_id FROM core.recovery_requests WHERE operation_id=%s
                                 ORDER BY updated_at DESC,recovery_id DESC LIMIT 1""",
        (op["operation_id"],),
    ).fetchone()
    return s.MergeOperationView(
        **{field: op[field] for field in s.MergeOperationView.model_fields if field in op},
        blocked_node_ids=blocked,
        recovery_request_id=recovery[0] if recovery else None,
    )


def read_operation(ctx, op_id):
    op = operation(ctx, op_id)
    _authorize_read(ctx, op)
    return _view(ctx, op)


def _authorize_read(ctx, op):
    if ctx.service_identity:
        from crewloom_core.db import reviews

        reviewer = ctx.as_user(op["requested_by"], minimum="REVIEWER")
        reviews.read_review(reviewer, op["review_id"])


def _gate(ctx, review_id, verification_id, head):
    from crewloom_core.db import reviews, runs

    review = reviews.read_review(ctx, review_id)
    stamp = review.latest_candidate_stamp or review.original_verification_stamp
    if stamp.verification_id != verification_id:
        raise conflict(s.ErrorCode.REAPPROVAL_REQUIRED, "Candidate is outside the current review")
    plan = runs.ensure_current(ctx, stamp.run_id)
    runs.ensure_environment(ctx, stamp, plan)
    if "MANIFEST_CHANGED" in review.invalidation_reasons:
        raise conflict(s.ErrorCode.MANIFEST_CHANGED, "Required specifications have changed")
    for code in (s.ErrorCode.TARGET_MOVED, s.ErrorCode.CAPABILITY_UNAVAILABLE):
        if code.value in review.invalidation_reasons:
            raise conflict(code, "The verified branch or repository is no longer ready")
    if not review.approval_valid or not review.integration_ready:
        raise conflict(s.ErrorCode.REAPPROVAL_REQUIRED, "Current review approval required")
    # Review decisions are returned in ascending decision_revision order.
    if review.decisions[-1].actor.user_id != ctx.actor:
        raise forbidden()
    if stamp.expected_target_head_sha != head:
        raise conflict(s.ErrorCode.TARGET_MOVED, "Target head differs from the verified candidate base")
    return stamp


def check_verified_branch(ctx, stamp):
    check_target_head(ctx, stamp)
    repo = row(
        ctx,
        "SELECT * FROM core.repositories WHERE pool_id=%s AND repository_id=%s",
        (ctx.pool_id, stamp.repository_id),
    )
    if not repo or repo["state"] != "READY" or not {"REF_CAS", "FENCE"} <= set(repo["capabilities"]):
        raise conflict(s.ErrorCode.CAPABILITY_UNAVAILABLE, "Repository writer is unavailable")


def check_target_head(ctx, stamp):
    observed = ctx.db.execute(
        """
        WITH observations AS (
            SELECT last_observed_head_sha AS head,head_observed_at AS observed
            FROM core.repositories WHERE pool_id=%s AND repository_id=%s AND default_branch=%s
            UNION ALL
            SELECT observed_target_head_sha,receipt_received_at FROM core.merge_operations
            WHERE pool_id=%s AND repository_id=%s AND target_branch=%s
        )
        SELECT head FROM observations WHERE head IS NOT NULL AND observed > (
            SELECT COALESCE(candidate_bound_at,created_at) FROM core.verification_runs WHERE run_id=%s
        ) ORDER BY observed DESC LIMIT 1
    """,
        (
            ctx.pool_id,
            stamp.repository_id,
            stamp.target_branch,
            ctx.pool_id,
            stamp.repository_id,
            stamp.target_branch,
            stamp.run_id,
        ),
    ).fetchone()
    if observed and observed[0] != stamp.expected_target_head_sha:
        raise conflict(s.ErrorCode.TARGET_MOVED, "A newer branch observation requires revalidation")


def prepare(ctx, payload):
    stamp = _gate(ctx, payload.review_id, payload.verification_id, payload.expected_target_head_sha)
    (member,) = ctx.db.execute(
        """SELECT membership_revision FROM core.actor_snapshots
                                WHERE pool_id=%s AND user_id=%s""",
        (ctx.pool_id, ctx.actor),
    ).fetchone()
    (token,) = ctx.db.execute(
        """UPDATE core.pool_controls SET next_fence=next_fence+1
                                WHERE pool_id=%s RETURNING next_fence""",
        (ctx.pool_id,),
    ).fetchone()
    op = row(
        ctx,
        """INSERT INTO core.merge_operations(pool_id,task_node_id,requested_by,
                requested_membership_revision,review_id,verification_id,repository_id,target_branch,
                expected_target_head_sha,candidate_commit_sha,binding_manifest_hash,fence_token,state,reservation_deadline)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'PREPARED',clock_timestamp()+interval '5 minutes')
                ON CONFLICT DO NOTHING RETURNING *""",
        (
            ctx.pool_id,
            stamp.task_node_id,
            ctx.actor,
            member,
            payload.review_id,
            stamp.verification_id,
            stamp.repository_id,
            stamp.target_branch,
            stamp.expected_target_head_sha,
            stamp.candidate_commit_sha,
            stamp.binding_manifest_hash,
            token,
        ),
    )
    if not op:
        raise conflict(s.ErrorCode.INTEGRATION_BUSY, "Branch has an active reservation")
    ctx.db.execute(
        """INSERT INTO core.merge_operation_bindings(operation_id,pool_id,node_id,revision)
                      SELECT %s,pool_id,node_id,locked_revision FROM core.context_pack_items
                      WHERE pool_id=%s AND pack_id=%s AND binding""",
        (op["operation_id"], ctx.pool_id, stamp.context_pack_id),
    )
    _event(ctx, op["operation_id"], "PREPARED")
    return _view(ctx, op)


def _transition(ctx, op, state):
    ctx.db.execute(
        "UPDATE core.merge_operations SET state=%s WHERE operation_id=%s", (state, op["operation_id"])
    )
    op["state"] = state
    _event(ctx, op["operation_id"], state)
    if state in ("COMMITTED", "ABORTED"):
        reservations.release_proposals(ctx, op["operation_id"])
        updated = ctx.db.execute(
            """UPDATE core.recovery_requests SET state='RESOLVED',updated_at=clock_timestamp()
                            WHERE operation_id=%s AND state IN ('QUEUED','INSPECTING')""",
            (op["operation_id"],),
        ).rowcount
        if updated:
            _event(ctx, op["operation_id"], "RESOLVED", "RECOVERY_CHANGED")
    if state == "COMMITTED":
        ctx.db.execute(
            "UPDATE core.tasks SET lifecycle='DONE' WHERE pool_id=%s AND task_node_id=%s",
            (ctx.pool_id, op["task_node_id"]),
        )
        tasks._event(ctx, op["task_node_id"])


def recheck_operation(ctx, operation_id):
    op = row(
        ctx,
        "SELECT * FROM core.merge_operations WHERE pool_id=%s AND operation_id=%s",
        (ctx.pool_id, operation_id),
    )
    if not op:
        raise missing()
    reviewer = ctx.as_user(
        op["requested_by"], minimum="REVIEWER", expected_revision=op["requested_membership_revision"]
    )
    _gate(reviewer, op["review_id"], op["verification_id"], op["expected_target_head_sha"])


def start(ctx, op):
    if op["state"] != "PREPARED":
        raise conflict()
    try:
        if op["invalidation_code"]:
            raise conflict(s.ErrorCode(op["invalidation_code"]), "Preparation was invalidated")
        recheck_operation(ctx, op["operation_id"])
    except DomainError as exc:
        if exc.status not in (403, 404, 409):
            raise
        _transition(ctx, op, "ABORTED")
        return JSONResponse(
            s.ErrorResponse(
                error_code=exc.code, message=str(exc), details=getattr(exc, "details", None)
            ).model_dump(mode="json"),
            status_code=exc.status,
        )
    (expired,) = ctx.db.execute("SELECT clock_timestamp() > %s", (op["reservation_deadline"],)).fetchone()
    if expired:
        raise conflict(s.ErrorCode.RESERVATION_DEADLINE_EXCEEDED, "Reservation start deadline has passed")
    ctx.db.execute(
        "UPDATE core.merge_operations SET writer_principal=%s WHERE operation_id=%s",
        (ctx.service_identity, op["operation_id"]),
    )
    _transition(ctx, op, "EXECUTING")
    return _view(ctx, op)


def cancel(ctx, op, reason):
    if op["state"] != "PREPARED":
        raise conflict(s.ErrorCode.RECOVERY_REQUIRED, "Only a prepared operation can be cancelled directly")
    ctx.db.execute(
        "UPDATE core.merge_operations SET cancellation_reason=%s WHERE operation_id=%s",
        (reason, op["operation_id"]),
    )
    _transition(ctx, op, "ABORTED")
    return _view(ctx, op)


def recovery_resolution(receipt, journal, fence):
    if receipt.writer_state != "FENCED":
        return "WAITING_FENCE"
    if journal:
        if receipt.operation_outcome == "APPLIED" and (
            receipt.observed_target_head_sha == receipt.candidate_commit_sha or receipt.candidate_is_ancestor
        ):
            return "COMMITTED"
        if receipt.operation_outcome == "NOT_APPLIED" and fence:
            return "ABORTED"
    return "WAITING_OPERATOR"


def _record_receipt(ctx, op, receipt):
    data = receipt.model_dump(mode="json")
    if any(str(op[k]) != str(data[k]) for k in IDENTITY):
        raise conflict(s.ErrorCode.RESULT_CONFLICT, "Receipt does not identify this reserved attempt")
    args = (op["operation_id"], ctx.service_identity, receipt.connector_receipt_id)
    existing = ctx.db.execute(
        """SELECT receipt FROM core.connector_receipts WHERE
                  (operation_id,service_principal,connector_receipt_id)=(%s,%s,%s)""",
        args,
    ).fetchone()
    if existing:
        if existing[0] != data:
            raise conflict(s.ErrorCode.RESULT_CONFLICT, "Receipt identity already has different content")
        return False
    ctx.db.execute(
        """INSERT INTO core.connector_receipts(operation_id,service_principal,connector_receipt_id,receipt)
                      VALUES (%s,%s,%s,%s)""",
        (*args, Jsonb(data)),
    )
    return True


def _artifact(ctx, op, artifact_id):
    return ctx.db.execute(
        """SELECT content_digest FROM core.artifact_catalog
                 WHERE pool_id=%s AND artifact_id=%s AND kind='EVIDENCE' AND repository_id=%s
                 AND commit_sha=%s AND redaction_state <> 'QUARANTINED'""",
        (ctx.pool_id, artifact_id, op["repository_id"], op["candidate_commit_sha"]),
    ).fetchone()


def _attestation(ctx, op, receipt, artifact_id, fields):
    if not isinstance(artifact_id, str) or not artifact_id or not (stored := _artifact(ctx, op, artifact_id)):
        return None
    raw = artifact_service.read_bytes(ctx, artifact_id, stored[0])
    try:
        attestation = json.loads(raw)
    except (ValueError, UnicodeError):
        return None
    expected = receipt.model_dump(mode="json")
    if isinstance(attestation, dict) and all(
        k in attestation and type(attestation[k]) is type(expected[k]) and attestation[k] == expected[k]
        for k in (*IDENTITY, *fields)
    ):
        return attestation
    return None


def _fence_confirmed(ctx, op, receipt, artifact_id):
    return (
        artifact_id != receipt.evidence_artifact_id
        and _attestation(ctx, op, receipt, artifact_id, ("writer_state",)) is not None
    )


def _finish(ctx, op, state, receipt):
    ctx.db.execute(
        """UPDATE core.merge_operations SET write_receipt=%s,receipt_principal=%s,
                      executor_receipt_id=%s,receipt_received_at=statement_timestamp(),observed_target_head_sha=%s
                      WHERE operation_id=%s""",
        (
            Jsonb(receipt.model_dump(mode="json")),
            ctx.service_identity,
            receipt.connector_receipt_id,
            receipt.observed_target_head_sha,
            op["operation_id"],
        ),
    )
    _transition(ctx, op, state)


def finalize(ctx, op, payload):
    if op["writer_principal"] != ctx.service_identity:
        raise forbidden()
    if not _record_receipt(ctx, op, payload.receipt) and op["state"] == payload.result:
        return _view(ctx, op)
    if op["state"] != "EXECUTING":
        raise conflict(s.ErrorCode.RECOVERY_REQUIRED, "Use recovery evidence for an uncertain operation")
    receipt = payload.receipt
    journal = _attestation(ctx, op, receipt, receipt.evidence_artifact_id, JOURNAL_FIELDS)
    fence = bool(
        journal
        and receipt.operation_outcome == "NOT_APPLIED"
        and _fence_confirmed(ctx, op, receipt, journal.get("fence_evidence_artifact_id"))
    )
    if recovery_resolution(receipt, journal is not None, fence) != payload.result:
        raise conflict(s.ErrorCode.RECOVERY_REQUIRED, "Observed head does not support the receipt")
    _finish(ctx, op, payload.result, receipt)
    return _view(ctx, op)


def recovery(ctx, recovery_id):
    item = row(
        ctx,
        """SELECT r.* FROM core.recovery_requests r JOIN core.merge_operations m USING(operation_id)
                       WHERE r.recovery_id=%s AND m.pool_id=%s""",
        (recovery_id, ctx.pool_id),
    )
    if not item:
        raise missing()
    return item, operation(ctx, item["operation_id"])


def _recovery_view(ctx, item, op):
    state = item["state"]
    terminal = op["state"] in ("ABORTED", "COMMITTED")
    actions = {
        "WAITING_FENCE": ["FENCE_WRITER"],
        "WAITING_OPERATOR": ["INSPECT_JOURNAL_AND_REF"],
        "QUEUED": ["INSPECT_OPERATION"],
        "INSPECTING": ["SUBMIT_EVIDENCE"],
    }
    next_actions = actions.get(state, [])
    if op["state"] == "PREPARED":
        next_actions = ["START_OR_CANCEL_PREPARED"]
    elif op["state"] == "ABORTED" and item["action"] == "RESUME":
        next_actions = ["VERIFY_NEW_CANDIDATE"]
    return s.RecoveryView(
        recovery_id=item["recovery_id"],
        operation_id=op["operation_id"],
        action=item["action"],
        state=state,
        observed_head_sha=op["observed_target_head_sha"],
        affected_branch=op["target_branch"],
        blocked_node_ids=_view(ctx, op).blocked_node_ids,
        next_actions=next_actions,
        updated_at=item["updated_at"],
        merge_outcome=op["state"] if terminal else None,
        reservation_released=terminal,
    )


def read_recovery(ctx, recovery_id):
    item, op = recovery(ctx, recovery_id)
    _authorize_read(ctx, op)
    return _recovery_view(ctx, item, op)


def request_recovery(ctx, op, payload):
    if op["state"] not in ACTIVE_STATES:
        raise conflict()
    existing = row(
        ctx,
        """SELECT * FROM core.recovery_requests WHERE operation_id=%s
                           AND state NOT IN ('FAILED','RESOLVED')""",
        (op["operation_id"],),
    )
    if existing:
        if existing["action"] == payload.action:
            return _recovery_view(ctx, existing, op)
        if op["state"] != "PREPARED" or payload.action != "CANCEL":
            raise conflict(s.ErrorCode.RECOVERY_REQUIRED, "An active recovery already exists")
        ctx.db.execute(
            "UPDATE core.recovery_requests SET state='RESOLVED',updated_at=clock_timestamp() WHERE recovery_id=%s",
            (existing["recovery_id"],),
        )
    if op["state"] == "PREPARED":
        # The pool mutex proves that no writer has received start authorization yet.
        if payload.action == "CANCEL":
            _transition(ctx, op, "ABORTED")
        state = "RESOLVED"
    else:
        _transition(ctx, op, "CANCEL_REQUESTED" if payload.action == "CANCEL" else "RECONCILING")
        state = "WAITING_FENCE"
    item = row(
        ctx,
        """INSERT INTO core.recovery_requests(operation_id,requested_by,action,reason,state)
                       VALUES (%s,%s,%s,%s,%s) RETURNING *""",
        (op["operation_id"], ctx.actor, payload.action, payload.reason, state),
    )
    _event(ctx, op["operation_id"], state, "RECOVERY_CHANGED")
    return _recovery_view(ctx, item, op)


def record_evidence(ctx, item, op, receipt):
    # Keep one immutable copy of each service attestation, including negative observations.
    fresh = _record_receipt(ctx, op, receipt)
    if not fresh:
        return _recovery_view(ctx, item, op)
    if op["state"] not in ("CANCEL_REQUESTED", "RECONCILING") or item["state"] in ("RESOLVED", "FAILED"):
        raise conflict()
    journal = fence = False
    if receipt.writer_state == "FENCED" and receipt.journal_verified:
        journal = _attestation(ctx, op, receipt, receipt.evidence_artifact_id, JOURNAL_FIELDS) is not None
        if journal and receipt.operation_outcome == "NOT_APPLIED" and receipt.fence_verified:
            fence = _fence_confirmed(ctx, op, receipt, receipt.fence_evidence_artifact_id)
    contradiction = (
        journal
        and ctx.db.execute(
            """
        SELECT 1 FROM core.recovery_evidence e JOIN core.recovery_requests r USING(recovery_id)
        WHERE r.operation_id=%s AND e.journal_confirmed
          AND e.evidence->>'operation_outcome' IN ('APPLIED','NOT_APPLIED')
          AND e.evidence->>'operation_outcome' <> %s LIMIT 1""",
            (op["operation_id"], receipt.operation_outcome),
        ).fetchone()
    )
    ctx.db.execute(
        """INSERT INTO core.recovery_evidence(recovery_id,service_principal,evidence,journal_confirmed)
                      VALUES (%s,%s,%s,%s)""",
        (item["recovery_id"], ctx.service_identity, Jsonb(receipt.model_dump(mode="json")), journal),
    )
    resolution = recovery_resolution(receipt, journal and not contradiction, fence)
    state = resolution
    op["observed_target_head_sha"] = receipt.observed_target_head_sha
    ctx.db.execute(
        "UPDATE core.merge_operations SET observed_target_head_sha=%s WHERE operation_id=%s",
        (receipt.observed_target_head_sha, op["operation_id"]),
    )
    if resolution in ("COMMITTED", "ABORTED"):
        _finish(ctx, op, resolution, receipt)
        state = "RESOLVED"
    item = row(
        ctx,
        """UPDATE core.recovery_requests SET state=%s,updated_at=clock_timestamp()
                       WHERE recovery_id=%s RETURNING *""",
        (state, item["recovery_id"]),
    )
    _event(ctx, op["operation_id"], state, "RECOVERY_CHANGED")
    return _recovery_view(ctx, item, op)


def list_items(ctx, query, *, recoveries=False):
    if recoveries:
        rows = ctx.db.execute(
            """SELECT r.recovery_id,m.task_node_id,r.state FROM core.recovery_requests r
                               JOIN core.merge_operations m USING(operation_id) WHERE pool_id=%s
                               ORDER BY r.updated_at DESC,r.recovery_id""",
            (ctx.pool_id,),
        ).fetchall()
        read, key = read_recovery, "recovery_id"
    else:
        rows = ctx.db.execute(
            """SELECT operation_id,task_node_id,state FROM core.merge_operations
                                WHERE pool_id=%s ORDER BY fence_token DESC""",
            (ctx.pool_id,),
        ).fetchall()
        read, key = read_operation, "operation_id"
    visible = []
    for identifier, task, state in rows:
        if query.task_node_id and task != query.task_node_id or query.status and state != query.status:
            continue
        if not query.status and (
            state in ("RESOLVED", "FAILED") if recoveries else state not in ACTIVE_STATES
        ):
            continue
        try:
            visible.append(read(ctx, identifier))
        except DomainError as exc:
            if exc.status not in (403, 404):
                raise
    return ctx.page(visible, query, key=lambda item: getattr(item, key))
