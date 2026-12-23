"""Administrative deletion and pool-scoped coordinator attestations."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from crewloom_core.api.access import access, authenticate, database, missing, mutation_key
from crewloom_core.config import Settings
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import deletions


router = APIRouter()
BASE = "/internal/v1/pools/{pool_id}/deletions"


@router.post(BASE, response_model=s.PoolDeletionView, status_code=202)
def create(pool_id: UUID, payload: s.PoolDeletionRequest, request: Request):
    with access(request, pool_id, "ADMIN", inactive_access="deletion") as ctx:
        return ctx.mutate(payload, lambda: deletions.create(ctx, payload), status=202, result_id_field="deletion_id",
                          canonical_path=BASE.format(pool_id=pool_id))


@router.get(BASE + "/{deletion_id}", response_model=s.PoolDeletionView)
def status(pool_id: UUID, deletion_id: UUID, request: Request):
    caller = authenticate(request, Settings())
    if caller == "provisioning":
        authority = {"service": "provisioning"}
    else:
        authority = {"capability": "deletion-coordinator", "allow_user": True}
    with access(request, pool_id, "ADMIN", inactive_access="tombstone", **authority) as ctx:
        return deletions.view(ctx, deletion_id)


@router.post(BASE + "/{deletion_id}/retry", response_model=s.PoolDeletionView)
def retry(pool_id: UUID, deletion_id: UUID, request: Request):
    with access(request, pool_id, "ADMIN", inactive_access="deletion") as ctx:
        return ctx.mutate({}, lambda: deletions.retry(ctx, deletion_id), result_id_field="deletion_id",
                          canonical_path=BASE.format(pool_id=pool_id) + f"/{deletion_id}/retry")


@router.post(BASE + "/{deletion_id}/evidence", response_model=s.PoolDeletionView)
def evidence(pool_id: UUID, deletion_id: UUID, payload: s.PoolDeletionEvidenceRequest, request: Request):
    with access(request, pool_id, capability="deletion-coordinator", inactive_access="tombstone",
                evidence_database=True) as ctx:
        mutation_key(request)
        recorded = deletions.check_receipt(ctx, deletion_id, payload)
        if ctx.lifecycle == "DELETED":
            if not recorded:
                raise missing()
            return deletions.view(ctx, deletion_id)
        return ctx.mutate(payload, lambda: deletions.evidence(ctx, deletion_id, payload),
                          on_replay=lambda _: deletions.view(ctx, deletion_id), result_id_field="deletion_id",
                          replay_without_body=recorded,
                          canonical_path=BASE.format(pool_id=pool_id) + f"/{deletion_id}/evidence")


@router.get("/internal/v1/deletions/by-key/{idempotency_key:path}", response_model=s.PoolDeletionLookupView)
def lookup(idempotency_key: s.Identifier, query: Annotated[s.PoolDeletionLookupQuery, Query()], request: Request):
    settings = Settings()
    caller = authenticate(request, settings)
    if (caller != "provisioning" or query.org_id not in settings.provisioning_org_ids
            or any(name.startswith("x-actor-") for name in request.headers)):
        raise missing()
    path = f"/internal/v1/pools/{query.pool_id}/deletions"
    with database(settings, domain=True) as db:
        row = db.execute("""
            SELECT d.deletion_id,CASE WHEN d.state='RETENTION' AND d.retain_until<=clock_timestamp()
                                      THEN 'PURGING' ELSE d.state END
            FROM core.knowledge_pools p JOIN core.pool_deletions d USING(pool_id)
            JOIN core.idempotency_records i ON i.result_resource_id=d.deletion_id::text
            WHERE p.org_id=%s AND p.project_id=%s AND p.pool_id=%s AND i.scope_key=%s
              AND i.method='POST' AND i.canonical_path=%s AND i.idempotency_key=%s
              AND i.status='COMPLETED' AND i.minimal_record_expires_at>statement_timestamp()
        """, (query.org_id, query.project_id, query.pool_id, str(query.pool_id), path, idempotency_key)).fetchone()
    if not row:
        raise missing()
    return s.PoolDeletionLookupView(deletion_id=row[0], state=row[1])
