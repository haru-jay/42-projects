"""Transactional pool provisioning for the service API."""

from uuid import UUID

from psycopg import Connection
from psycopg.types.json import Jsonb

from crewloom_core.contracts.shared_schemas import (
    AutomationPolicy,
    CreatePoolRequest,
    CreatePoolResponse,
    canonical_hash,
)


class IdempotencyConflict(Exception):
    """The caller reused a key with a different payload."""


class PoolInactive(Exception):
    """The organization/project identity has entered deletion."""


def _active_project(db: Connection, org_id: str, project_id: str):
    row = db.execute("""
        SELECT pool_id, pool_revision, automation_policy FROM core.knowledge_pools
        WHERE org_id = %s AND project_id = %s AND lifecycle = 'ACTIVE'
        FOR SHARE
    """, (org_id, project_id)).fetchone()
    if row is None:
        raise PoolInactive
    return row


def _initialize_pool(db: Connection, pool_id: UUID, request: CreatePoolRequest, policy: dict) -> None:
    snapshot = request.org_policy_snapshot
    db.execute("INSERT INTO core.pool_controls (pool_id) VALUES (%s)", (pool_id,))
    db.execute("INSERT INTO core.event_delivery_counters (pool_id) VALUES (%s)", (pool_id,))
    db.execute("INSERT INTO core.canvas_layout_versions (pool_id, layout_revision) VALUES (%s, 1)", (pool_id,))
    db.execute("""
        INSERT INTO core.pool_policy_revisions
            (pool_id, revision, policy, review_reuse, actor_id, inherited_org_revision)
        VALUES (%s, 1, %s, %s, 'provisioning', %s)
    """, (pool_id, Jsonb(policy), snapshot.review_reuse if snapshot else "DISJOINT_PATHS",
          snapshot.org_policy_revision if snapshot else None))
    with db.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO core.actor_snapshots
                (pool_id, user_id, display_name, role, domain_label, is_active, membership_revision)
            VALUES (%s, %s, %s, %s, %s, %s, 1)
        """, [(pool_id, a.user_id, a.display_name, a.role.value, a.domain_label, a.is_active)
              for a in request.initial_members])


def provision_pool(db: Connection, request: CreatePoolRequest, key: str) -> tuple[int, CreatePoolResponse]:
    """Claim the request key and initialize the project in the caller's transaction."""
    digest = canonical_hash(request.model_dump(mode="json"))
    project = (request.org_id, request.project_id)
    identity = (request.org_id, "provisioning", "POST", "/internal/v1/pools", key)
    claimed = db.execute("""
        INSERT INTO core.idempotency_records
            (scope_key, principal, method, canonical_path, idempotency_key, request_hash)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT DO NOTHING RETURNING 1
    """, (*identity, digest)).fetchone()
    if claimed is None:
        # A separate statement sees the concurrent winner after ON CONFLICT waited for it.
        saved_hash, status, body = db.execute("""
            SELECT request_hash, response_status, response_body FROM core.idempotency_records
            WHERE (scope_key, principal, method, canonical_path, idempotency_key) = (%s,%s,%s,%s,%s)
        """, identity).fetchone()
        if saved_hash != digest:
            raise IdempotencyConflict
        _active_project(db, *project)
        return status, CreatePoolResponse.model_validate(body)

    snapshot = request.org_policy_snapshot
    policy = (snapshot.policy if snapshot else AutomationPolicy()).model_dump(mode="json")
    row = db.execute("""
        INSERT INTO core.knowledge_pools (org_id, project_id, project_name, automation_policy)
        VALUES (%s, %s, %s, %s) ON CONFLICT (org_id, project_id) DO NOTHING
        RETURNING pool_id, pool_revision, automation_policy
    """, (*project, request.project_name, Jsonb(policy))).fetchone()
    if row is None:
        status = 200
        row = _active_project(db, *project)
    else:
        status = 201
        _initialize_pool(db, row[0], request, policy)

    pool_id, revision, stored_policy = row
    response = CreatePoolResponse(pool_id=pool_id, pool_revision=revision, automation_policy=stored_policy)
    db.execute("""
        UPDATE core.idempotency_records
        SET status = 'COMPLETED', response_status = %s, response_body = %s, result_resource_id = %s,
            completed_at = statement_timestamp(),
            full_response_expires_at = statement_timestamp() + interval '720 hours',
            minimal_record_expires_at = statement_timestamp() + interval '2160 hours'
        WHERE (scope_key, principal, method, canonical_path, idempotency_key) = (%s,%s,%s,%s,%s)
    """, (status, Jsonb(response.model_dump(mode="json")), str(pool_id), *identity))
    return status, response
