from types import SimpleNamespace
from uuid import UUID

import psycopg
import pytest

from crewloom_core.api.access import DomainError, PoolAccess
from crewloom_core.config import Settings
from crewloom_core.worker import jobs


@pytest.fixture
def queue(database_url, pool_id):
    with psycopg.connect(database_url, autocommit=True) as db:
        yield PoolAccess(
            db,
            SimpleNamespace(headers={}),
            UUID(pool_id),
            "member-1",
            "OWNER",
            "service-api:member-1",
            1,
            Settings(),
        )


def enqueue(queue, state="QUEUED"):
    return jobs.enqueue(queue, "INDEX", {"nodes": []}, fingerprint="index-all", state=state)


def test_reclaim_expired_job_ignores_old_token_and_retries_same_input(queue, monkeypatch):
    job_id = enqueue(queue)
    assert enqueue(queue) == job_id
    claim = jobs.claim(queue.db, pool_id=queue.pool_id)
    assert claim["job_id"] == job_id
    assert jobs.claim(queue.db, pool_id=queue.pool_id) is None
    queue.db.execute(
        "UPDATE core.derived_jobs SET locked_until=now()-interval '1 second' WHERE job_id=%s", (job_id,)
    )
    newer = jobs.claim(queue.db, pool_id=queue.pool_id)
    assert newer["claim_token"] != claim["claim_token"]
    assert not jobs.execute_claim(queue.settings, claim)
    calls = []

    def process(ctx, job):
        calls.append(ctx.actor)
        return {"count": 2}

    monkeypatch.setattr(jobs, "_dispatch", lambda kind: (lambda ctx, job: None, process))
    assert jobs.execute_claim(queue.settings, newer)
    assert (jobs.get(queue, job_id)["state"], calls) == ("READY", ["member-1"])
    assert not jobs.execute_claim(queue.settings, newer)


def test_waiting_job_needs_explicit_approval_and_revoked_actor_cannot_run(queue, monkeypatch):
    job_id = enqueue(queue, "WAITING_APPROVAL")
    assert not jobs.run_once(queue.settings, pool_id=queue.pool_id)
    jobs.decide(queue, job_id, True)
    queue.db.execute(
        "UPDATE core.actor_snapshots SET membership_revision=2 WHERE pool_id=%s AND user_id=%s",
        (queue.pool_id, queue.actor),
    )
    monkeypatch.setattr(jobs, "_dispatch", lambda kind: pytest.fail("revoked job reached its handler"))
    assert jobs.run_once(queue.settings, pool_id=queue.pool_id)
    job = jobs.get(queue, job_id)
    assert job["state"] == "FAILED" and job["error"] == "ACTOR_CONTEXT_STALE"


def test_worker_failure_rolls_back_and_redacts_error(queue, monkeypatch):
    job_id = enqueue(queue)

    def fail(ctx, job):
        ctx.db.execute("UPDATE core.knowledge_pools SET pool_revision=777 WHERE pool_id=%s", (ctx.pool_id,))
        raise ValueError("private test value")

    monkeypatch.setattr(jobs, "_dispatch", lambda kind: (lambda ctx, job: None, fail))
    assert jobs.run_once(queue.settings, pool_id=queue.pool_id)
    assert jobs.get(queue, job_id)["error"] == "PROCESSING_FAILED"
    (revision,) = queue.db.execute(
        "SELECT pool_revision FROM core.knowledge_pools WHERE pool_id=%s", (queue.pool_id,)
    ).fetchone()
    assert revision != 777
    monkeypatch.setattr(jobs, "_dispatch", lambda kind: (lambda ctx, job: None, lambda ctx, job: {}))
    jobs.retry(queue, job_id)
    assert jobs.run_once(queue.settings, pool_id=queue.pool_id)
    assert jobs.get(queue, job_id)["state"] == "READY"
    with pytest.raises(DomainError):
        jobs.retry(queue, job_id)


def test_model_processing_leaves_project_writable_and_discards_stale_output(queue, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    job_id = enqueue(queue)
    waiting, release = Event(), Event()

    def process(ctx, job):
        waiting.set()
        assert release.wait(10)
        return {"from_previous_revision": True}

    monkeypatch.setattr(jobs, "_dispatch", lambda kind: (lambda ctx, job: None, process))
    with ThreadPoolExecutor(max_workers=1) as executor:
        work = executor.submit(jobs.run_once, queue.settings, pool_id=queue.pool_id)
        try:
            assert waiting.wait(10)
            with queue.db.transaction():
                queue.db.execute(
                    "SELECT 1 FROM core.knowledge_pools WHERE pool_id=%s FOR UPDATE NOWAIT", (queue.pool_id,)
                )
                queue.db.execute(
                    "UPDATE core.knowledge_pools SET pool_revision=pool_revision+1 WHERE pool_id=%s",
                    (queue.pool_id,),
                )
        finally:
            release.set()
        assert work.result(timeout=15)
    job = jobs.get(queue, job_id)
    assert job["state"] == "QUEUED" and job["result"] is None
    assert jobs.run_once(queue.settings, pool_id=queue.pool_id)
    assert jobs.get(queue, job_id)["state"] == "READY"


def test_expired_leases_exhaust_the_automatic_attempt_budget_and_admin_can_restart(queue, monkeypatch):
    monkeypatch.setenv("CORE_WORKER_MAX_AUTOMATIC_ATTEMPTS", "2")
    job_id = jobs.enqueue(queue, "INDEX", {"targets": {"readable": 1}}, fingerprint="retry-limit")
    handled = []
    monkeypatch.setattr(jobs, "_dispatch", lambda kind: (lambda ctx, job: None, lambda ctx, job: handled.append(1) or {}))
    for _ in range(2):
        claim = jobs.claim(queue.db, pool_id=queue.pool_id)
        assert claim["state"] == "RUNNING"
        queue.db.execute("UPDATE core.derived_jobs SET locked_until=now() WHERE job_id=%s", (job_id,))
    assert jobs.run_once(pool_id=queue.pool_id)
    job = jobs.get(queue, job_id)
    assert (job["state"], job["error"], job["attempts"], handled) == ("FAILED", "AUTOMATIC_RETRY_LIMIT", 2, [])
    event_revision, pool_revision = queue.db.execute("""
        SELECT max(e.pool_revision),p.pool_revision FROM core.outbox_events e
        JOIN core.knowledge_pools p USING(pool_id) WHERE e.pool_id=%s AND e.payload->>'job_id'=%s
        GROUP BY p.pool_revision
    """, (queue.pool_id, str(job_id))).fetchone()
    assert event_revision == pool_revision
    jobs.retry(queue, job_id)
    assert jobs.run_once(pool_id=queue.pool_id)
    assert jobs.get(queue, job_id)["attempts"] == 3
    assert handled == [1]


def test_retry_rechecks_original_delegation_before_requeue(queue, monkeypatch):
    job_id = enqueue(queue)
    queue.db.execute("UPDATE core.derived_jobs SET state='FAILED' WHERE job_id=%s", (job_id,))
    queue.db.execute("UPDATE core.actor_snapshots SET membership_revision=2 WHERE pool_id=%s", (queue.pool_id,))
    monkeypatch.setattr(jobs, "_dispatch", lambda kind: (lambda ctx, job: None, None))
    with pytest.raises(DomainError) as revoked:
        jobs.retry(queue, job_id)
    assert revoked.value.code == "ACTOR_CONTEXT_STALE"
    assert jobs.get(queue, job_id)["state"] == "FAILED"
