"""Scan submitted verification files under the same pool lock as explicit scans."""

from uuid import uuid4

from starlette.requests import Request

from crewloom_core.api.access import DomainError, PoolAccess, database
from crewloom_core.db import artifacts


def run_once(settings, *, pool_id=None):
    if not settings.artifact_service_url or not settings.artifact_access_key:
        return False
    with database(settings) as db:
        row = db.execute("""
            SELECT p.pool_id, p.pool_revision, a.artifact_id
            FROM core.artifact_catalog a JOIN core.knowledge_pools p USING(pool_id)
            WHERE a.evidence_scan_due_at <= clock_timestamp() AND p.lifecycle='ACTIVE'
              AND (%s::uuid IS NULL OR p.pool_id=%s)
            ORDER BY a.evidence_scan_due_at LIMIT 1 FOR UPDATE OF p SKIP LOCKED
        """, (pool_id, pool_id)).fetchone()
        if not row:
            return False
        pool, revision, artifact = row
        request = Request({"type": "http", "headers": [(b"x-request-id", str(uuid4()).encode("ascii"))]})
        ctx = PoolAccess(db, request, pool, "evidence-worker", "GUEST", "evidence-worker", revision, settings)
        try:
            with db.transaction():
                artifacts.scan(ctx, artifact)
        except DomainError:
            # A missing file, unavailable store or unconfirmed copy never counts as verified.
            db.execute("""
                UPDATE core.artifact_catalog SET evidence_scan_due_at=clock_timestamp()+interval '30 seconds'
                WHERE pool_id=%s AND artifact_id=%s
            """, (pool, artifact))
        else:
            db.execute("UPDATE core.knowledge_pools SET pool_revision=pool_revision+1 WHERE pool_id=%s", (pool,))
        return True
