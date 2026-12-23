"""Durable claims for model-derived work. Domain facts and completion commit together."""

from uuid import uuid4

from psycopg.errors import DeadlockDetected, LockNotAvailable
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from starlette.requests import Request

from crewloom_core.api.access import DomainError, PoolAccess, database, forbidden, missing, role_allows
from crewloom_core.config import Settings
from crewloom_core.contracts.shared_schemas import ErrorCode


def _row(db, query, args):
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(query, args).fetchone()


def enqueue(ctx, kind, payload, *, fingerprint, state="QUEUED"):
    if state not in {"QUEUED", "WAITING_APPROVAL", "NOTIFIED"}:
        raise ValueError("Invalid initial job state")
    member = ctx.db.execute(
        """
        SELECT membership_revision FROM core.actor_snapshots WHERE pool_id=%s AND user_id=%s AND is_active
    """,
        (ctx.pool_id, ctx.actor),
    ).fetchone()
    if not member:
        raise missing()
    key = (ctx.pool_id, kind, ctx.actor, member[0], fingerprint)
    row = ctx.db.execute(
        """
        INSERT INTO core.derived_jobs(pool_id,kind,requested_by,membership_revision,input_fingerprint,payload,state)
        VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING job_id
    """,
        (*key, Jsonb(payload), state),
    ).fetchone()
    if row:
        return row[0]
    return ctx.db.execute(
        """
        SELECT job_id FROM core.derived_jobs WHERE (pool_id,kind,requested_by,membership_revision,input_fingerprint)
        = (%s,%s,%s,%s,%s)
    """,
        key,
    ).fetchone()[0]


def get(ctx, job_id):
    row = _row(
        ctx.db, "SELECT * FROM core.derived_jobs WHERE pool_id=%s AND job_id=%s", (ctx.pool_id, job_id)
    )
    if not row:
        raise missing()
    return row


def _dispatch(kind):
    if kind == "INDEX":
        from crewloom_core.db import rag

        return rag.authorize_index, rag.process_index
    from crewloom_core.db import analysis

    return analysis.authorize_job, {
        "DRIFT": analysis.process_drift,
        "REVIEW_EXPLANATION": analysis.process_explanation,
    }[kind]


def authorize(ctx, job_id):
    job = get(ctx, job_id)
    _dispatch(job["kind"])[0](ctx, job)
    return job


def _operator_fields(job):
    return {name: job[name] for name in ("job_id", "state", "error", "attempts")}


def authorize_retry(ctx, job_id):
    if not role_allows(ctx.role, "ADMIN"):
        raise forbidden()
    job = get(ctx, job_id)
    if job["kind"] == "DRIFT":
        from crewloom_core.db.analysis import authorize_drift_retry

        authorize_drift_retry(ctx, job)
    else:
        authorize_inputs, _ = _dispatch(job["kind"])
        requester = ctx.as_user(job["requested_by"], expected_revision=job["membership_revision"])
        authorize_inputs(requester, job)
        if ctx.actor != requester.actor:
            authorize_inputs(ctx, job)
    return _operator_fields(job)


def _transition(ctx, job_id, old, new):
    row = ctx.db.execute(
        """
        UPDATE core.derived_jobs SET state=%s,error=NULL,completed_at=NULL
        WHERE pool_id=%s AND job_id=%s AND state=%s RETURNING job_id
    """,
        (new, ctx.pool_id, job_id, old),
    ).fetchone()
    if not row:
        raise DomainError(409, ErrorCode.REVISION_CONFLICT, "Job state changed")
    return get(ctx, job_id)


def retry(ctx, job_id):
    authorize_retry(ctx, job_id)
    job = _transition(ctx, job_id, "FAILED", "QUEUED")
    ctx.db.execute("UPDATE core.derived_jobs SET automatic_attempts=0 WHERE job_id=%s", (job_id,))
    return _operator_fields(job)


def decide(ctx, job_id, approve):
    return _transition(ctx, job_id, "WAITING_APPROVAL", "QUEUED" if approve else "REJECTED")


def claim(db, *, pool_id=None, attempt_limit=None):
    # The claim commits before the expensive work, so another process can reclaim a crashed worker.
    if attempt_limit is None:
        attempt_limit = Settings().worker_max_automatic_attempts
    # The trigger emits terminal events at the next pool revision. Lock the pool with
    # the job so the failure, event and cursor epoch commit in the same transaction.
    with db.transaction():
        job = _row(
            db,
            """
            WITH next_job AS (
                SELECT j.job_id,j.automatic_attempts >= %s AS exhausted
                FROM core.knowledge_pools p JOIN core.derived_jobs j USING(pool_id)
                WHERE p.lifecycle='ACTIVE' AND (%s::uuid IS NULL OR j.pool_id=%s)
                  AND (j.state='QUEUED' OR (j.state='RUNNING' AND j.locked_until <= clock_timestamp()))
                ORDER BY j.created_at,j.job_id LIMIT 1 FOR UPDATE OF p,j SKIP LOCKED
            )
            UPDATE core.derived_jobs j SET state=CASE WHEN n.exhausted THEN 'FAILED' ELSE 'RUNNING' END,
                claim_token=CASE WHEN NOT n.exhausted THEN %s::uuid END,
                locked_until=CASE WHEN NOT n.exhausted THEN clock_timestamp()+interval '10 minutes' END,
                attempts=attempts+(NOT n.exhausted)::int,
                automatic_attempts=automatic_attempts+(NOT n.exhausted)::int,
                completed_at=CASE WHEN n.exhausted THEN clock_timestamp() END,
                error=CASE WHEN n.exhausted THEN 'AUTOMATIC_RETRY_LIMIT' END
            FROM next_job n WHERE j.job_id=n.job_id RETURNING j.*
            """,
            (attempt_limit, pool_id, pool_id, uuid4()),
        )
        if job and job["state"] == "FAILED":
            db.execute(
                "UPDATE core.knowledge_pools SET pool_revision=pool_revision+1 WHERE pool_id=%s",
                (job["pool_id"],),
            )
    return job


class _LeaseLost(Exception):
    pass


class _InputsChanged(Exception):
    pass


def _guard_provider(settings, job, revision):
    # Renew only this live lease, and only against the original authorization epoch.
    with database(settings) as db:
        current = db.execute(
            """
            UPDATE core.derived_jobs j SET locked_until=clock_timestamp()+interval '10 minutes'
            FROM core.knowledge_pools p WHERE j.pool_id=p.pool_id AND p.pool_id=%s AND p.lifecycle='ACTIVE'
              AND p.pool_revision=%s AND j.job_id=%s AND j.claim_token=%s AND j.locked_until>clock_timestamp()
            RETURNING j.job_id
        """,
            (job["pool_id"], revision, job["job_id"], job["claim_token"]),
        ).fetchone()
    if not current:
        raise _InputsChanged()


def _complete(db, job, state, *, result=None, error=None):
    row = db.execute(
        """
        UPDATE core.derived_jobs SET state=%s,result=%s,error=%s,completed_at=clock_timestamp(),
            claim_token=NULL,locked_until=NULL
        WHERE job_id=%s AND state='RUNNING' AND claim_token=%s AND locked_until>clock_timestamp()
        RETURNING job_id
    """,
        (state, Jsonb(result) if result is not None else None, error, job["job_id"], job["claim_token"]),
    ).fetchone()
    if not row:
        raise _LeaseLost()


def execute_claim(settings, claimed):
    try:
        with database(settings) as db:
            pool = db.execute(
                """
                SELECT lifecycle,pool_revision FROM core.knowledge_pools WHERE pool_id=%s
            """,
                (claimed["pool_id"],),
            ).fetchone()
            job = _row(
                db,
                """
                SELECT * FROM core.derived_jobs WHERE pool_id=%s AND job_id=%s AND claim_token=%s
                  AND state='RUNNING' AND locked_until>clock_timestamp()
            """,
                (claimed["pool_id"], claimed["job_id"], claimed["claim_token"]),
            )
            if job is None:
                return False
            try:
                with db.transaction():
                    if not pool or pool[0] != "ACTIVE":
                        raise DomainError(409, ErrorCode.POOL_DELETING, "Pool inactive")
                    request = Request(
                        {
                            "type": "http",
                            "method": "POST",
                            "path": "/",
                            "headers": [(b"x-request-id", str(job["job_id"]).encode("ascii"))],
                        }
                    )
                    request.state.before_model_call = lambda: _guard_provider(settings, job, pool[1])
                    ctx = PoolAccess(
                        db,
                        request,
                        job["pool_id"],
                        job["requested_by"],
                        "GUEST",
                        "derived-worker",
                        pool[1],
                        settings,
                    )
                    ctx = ctx.as_user(ctx.actor, expected_revision=job["membership_revision"])
                    authorize_input, process = _dispatch(job["kind"])
                    authorize_input(ctx, job)
                    result = process(ctx, job)
                    # Serialize only publication. Concurrent ACL or source changes invalidate speculative work.
                    current = db.execute(
                        """
                        SELECT pool_revision FROM core.knowledge_pools WHERE pool_id=%s FOR UPDATE NOWAIT
                    """,
                        (ctx.pool_id,),
                    ).fetchone()
                    if current[0] != pool[1]:
                        raise _InputsChanged()
                    _complete(db, job, "READY", result=result)
            except _LeaseLost:
                raise
            except (_InputsChanged, LockNotAvailable, DeadlockDetected):
                # The savepoint rolled back every derived row. Yield the lease; a new attempt reads live inputs.
                db.execute(
                    """
                    UPDATE core.derived_jobs SET state='QUEUED',claim_token=NULL,locked_until=NULL
                    WHERE job_id=%s AND claim_token=%s
                """,
                    (job["job_id"], job["claim_token"]),
                )
                return True
            except Exception as exc:
                # Provider text, SQL details and source fragments must not become public job errors.
                code = exc.code.value if isinstance(exc, DomainError) else "PROCESSING_FAILED"
                _complete(db, job, "FAILED", error=code)
            db.execute(
                "UPDATE core.knowledge_pools SET pool_revision=pool_revision+1 WHERE pool_id=%s",
                (job["pool_id"],),
            )
            return True
    except _LeaseLost:
        return False


def run_once(settings=None, *, pool_id=None):
    settings = settings or Settings()
    with database(settings) as db:
        job = claim(db, pool_id=pool_id, attempt_limit=settings.worker_max_automatic_attempts)
    if not job:
        return False
    return job["state"] == "FAILED" or execute_claim(settings, job)
