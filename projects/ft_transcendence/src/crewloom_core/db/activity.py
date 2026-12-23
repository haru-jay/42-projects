"""Queue session-manager observations under the same pool lock as pack transitions."""

from psycopg.types.json import Jsonb

from crewloom_core.api.access import DomainError, missing
from crewloom_core.api.model_output import project
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import packs
from crewloom_core.db.knowledge import conflict


def confirmed_session(ctx, session_id):
    # Pack restore is task-qualified; activity grants and sequence queries are
    # session-qualified. A reused legacy session ID has no unique activity holder.
    pointers = ctx.db.execute("""
        SELECT task_node_id,pack_id FROM core.session_current_packs WHERE pool_id=%s AND session_id=%s LIMIT 2
    """, (ctx.pool_id, session_id)).fetchall()
    if len(pointers) != 1:
        raise missing()
    return pointers[0]


def sequence_status(ctx, session_id, query):
    confirmed_session(ctx, session_id)
    identity = (ctx.pool_id, session_id, query.sequence_no)
    accepted = ctx.db.execute("""
        SELECT request_key=%s,accepted_pack_id,job_id FROM core.operator_jobs
        WHERE (pool_id,session_id,sequence_no)=(%s,%s,%s)
    """, (query.request_key, *identity)).fetchone()
    if accepted:
        matches, pack_id, job_id = accepted
        receipt = {"accepted_pack_id": pack_id, "job_id": job_id} if matches else {}
        return s.ActivitySequenceStatusView(session_id=session_id, sequence_no=query.sequence_no,
                                           status="ACCEPTED", request_key_matches=matches, **receipt)
    closed = ctx.db.execute("""
        SELECT 1 FROM core.closed_activity_attempts WHERE
            (pool_id,session_id,sequence_no,request_key)=(%s,%s,%s,%s)
    """, (*identity, query.request_key)).fetchone()
    return s.ActivitySequenceStatusView(session_id=session_id, sequence_no=query.sequence_no,
                                       status="NOT_ACCEPTED" if closed else "UNDETERMINED", request_key_matches=None)


def _receipt(row, status):
    job, event, queued, pack = row
    return s.EventQueuedResponse(job_id=job, event_id=event, queued_at=queued, accepted_pack_id=pack, status=status)


def duplicate(ctx, payload, key):
    row = ctx.db.execute("""
        SELECT job_id,event_id,queued_at,accepted_pack_id,payload_hash FROM core.operator_jobs
        WHERE pool_id=%s AND request_key=%s
    """, (ctx.pool_id, key)).fetchone()
    if row is None:
        return None
    if row[4] != s.canonical_hash(payload.model_dump(mode="json")):
        raise DomainError(409, s.ErrorCode.IDEMPOTENCY_CONFLICT, "Key already used for a different request")
    return _receipt(row[:4], "DUPLICATE")


def _check_observation(ctx, event, previous):
    snapshot = event.code_snapshot
    for pack_id in {snapshot.context_pack_id, event.started_pack_id} - {None}:
        if not ctx.db.execute("""
            SELECT 1 FROM core.context_packs WHERE (pool_id,task_node_id,session_id,pack_id)=(%s,%s,%s,%s)
                AND pack_purpose='DEVELOPMENT'
        """, (ctx.pool_id, event.task_node_id, event.session_id, pack_id)).fetchone():
            raise missing()
    repo = ctx.db.execute("""
        SELECT object_format FROM core.repositories WHERE pool_id=%s AND repository_id=%s
    """, (ctx.pool_id, snapshot.repository_id)).fetchone()
    if not repo:
        raise missing()
    if repo[0] and any(len(sha) != {"sha1": 40, "sha256": 64}[repo[0]]
                       for sha in (snapshot.base_commit_sha, snapshot.head_commit_sha) if sha):
        raise DomainError(422, s.ErrorCode.VALIDATION_ERROR, "Commit must match the repository format")
    if snapshot.source_artifact_id and not ctx.db.execute("""
        SELECT 1 FROM core.artifact_catalog WHERE (pool_id,artifact_id,repository_id,commit_sha)=(%s,%s,%s,%s)
            AND kind='SOURCE'
    """, (ctx.pool_id, snapshot.source_artifact_id, snapshot.repository_id, snapshot.head_commit_sha)).fetchone():
        raise missing()
    if previous and previous[1] == snapshot.repository_id and previous[2] != snapshot.base_commit_sha:
        raise conflict("The start commit must match the preceding observation")
    if ctx.db.execute("""
        SELECT 1 FROM core.operator_jobs WHERE (pool_id,producer_id,event_id)=(%s,%s,%s)
    """, (ctx.pool_id, event.producer_id, event.event_id)).fetchone():
        raise conflict("The event was already submitted")
    # Keep accepted observations intact. Inline secrets require a corrected,
    # sanitized report; the original is never copied into the operator queue.
    payload = event.model_dump(mode="json")
    if project(payload) != payload:
        raise DomainError(403, s.ErrorCode.SECRET_REVIEW_REQUIRED, "Activity requires secret review")
    return payload


def enqueue(ctx, event, key, accepted_pack_id):
    prior_receipt = duplicate(ctx, event, key)
    if prior_receipt:
        return prior_receipt
    previous = ctx.db.execute("""
        SELECT sequence_no,payload#>>'{code_snapshot,repository_id}',payload#>>'{code_snapshot,head_commit_sha}'
        FROM core.operator_jobs WHERE pool_id=%s AND session_id=%s ORDER BY sequence_no DESC LIMIT 1
    """, (ctx.pool_id, event.session_id)).fetchone()
    next_no = previous[0] + 1 if previous else 1
    if event.sequence_no != next_no:
        raise conflict("The session sequence is occupied or an earlier report is missing")
    closed_count, closed_key, closed_parent = ctx.db.execute("""
        SELECT count(*),bool_or(request_key=%s),bool_or(request_key=%s)
        FROM core.closed_activity_attempts WHERE (pool_id,session_id,sequence_no)=(%s,%s,%s)
    """, (key, event.correction_of_request_key, ctx.pool_id, event.session_id, event.sequence_no)).fetchone()
    if closed_key or (event.correction_of_request_key is not None and not closed_parent):
        raise conflict("The attempt is closed or its correction has no confirmed rejection")
    if closed_count and event.correction_of_request_key is None:
        raise conflict("The correction must identify the rejected attempt")
    try:
        payload = _check_observation(ctx, event, previous)
    except DomainError as failure:
        # Commit the terminal rejection and the block on delayed delivery together.
        # Failures of storage, authentication and ordering never close an attempt.
        ctx.db.execute("""
            INSERT INTO core.closed_activity_attempts(pool_id,task_node_id,session_id,sequence_no,request_key)
            VALUES (%s,%s,%s,%s,%s)
        """, (ctx.pool_id, event.task_node_id, event.session_id, event.sequence_no, key))
        return failure
    row = ctx.db.execute("""
        INSERT INTO core.operator_jobs(pool_id,task_node_id,session_id,sequence_no,producer_id,event_id,
            request_key,correction_of_request_key,payload_hash,payload,accepted_pack_id)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        RETURNING job_id,event_id,queued_at,accepted_pack_id
    """, (ctx.pool_id, event.task_node_id, event.session_id, event.sequence_no, event.producer_id,
          event.event_id, key, event.correction_of_request_key, s.canonical_hash(payload), Jsonb(payload),
          accepted_pack_id)).fetchone()
    return _receipt(row, "QUEUED")


def job_status(ctx, job_id):
    row = ctx.db.execute("""
        SELECT accepted_pack_id,state,attempt_count,last_error,session_id FROM core.operator_jobs WHERE pool_id=%s AND job_id=%s
    """, (ctx.pool_id, job_id)).fetchone()
    if row:
        confirmed_session(ctx, row[4])
        packs.read_pack(ctx, row[0])
        return s.OperatorJobView(job_id=job_id, state=row[1], attempt_count=row[2], last_error=row[3])
