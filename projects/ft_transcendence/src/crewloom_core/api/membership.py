from uuid import UUID

from fastapi import APIRouter, Request
from psycopg.types.json import Jsonb

from crewloom_core.api.access import DomainError, access
from crewloom_core.db import reservations
from crewloom_core.contracts.shared_schemas import (
    ActorSnapshot, ActorSyncRequest, ActorSyncResponse, ErrorCode, PolicyUpdateRequest, PolicyView,
)

router = APIRouter(prefix="/internal/v1/pools/{pool_id}")


def _policy(ctx):
    revision, policy, reuse, org_revision = ctx.db.execute("""
        SELECT revision,policy,review_reuse,inherited_org_revision FROM core.pool_policy_revisions
        WHERE pool_id=%s ORDER BY revision DESC LIMIT 1
    """, (ctx.pool_id,)).fetchone()
    return PolicyView(revision=revision, policy=policy, review_reuse=reuse, inherited_org_revision=org_revision)


def _event(ctx, kind, identifier, revision):
    body = {"event_type": kind, "resource_id": identifier, "revision": revision}
    ctx.db.execute("""INSERT INTO core.outbox_events (pool_id,pool_revision,event_type,payload)
                      VALUES (%s,%s,%s,%s)""", (ctx.pool_id, ctx.pool_revision + 1, kind, Jsonb(body)))


@router.post("/actors/sync", response_model=ActorSyncResponse)
def sync_actor(pool_id: UUID, payload: ActorSyncRequest, request: Request):
    with access(request, pool_id, service="membership-sync", inactive_access="membership") as ctx:
        def synchronize():
            member = payload.actor
            current = ctx.db.execute("""
                SELECT display_name,role,domain_label,is_active,membership_revision FROM core.actor_snapshots
                WHERE pool_id=%s AND user_id=%s
            """, (pool_id, member.user_id)).fetchone()
            if current and current[4] >= payload.membership_revision:
                saved = ActorSnapshot(user_id=member.user_id, display_name=current[0], role=current[1],
                                      domain_label=current[2], is_active=current[3])
                if current[4] == payload.membership_revision and saved != member:
                    raise DomainError(409, ErrorCode.REVISION_CONFLICT, "Membership revision already has other content")
                return ActorSyncResponse(actor=saved, requested_revision=payload.membership_revision,
                                         stored_revision=current[4], applied=False)
            ctx.db.execute("""
                INSERT INTO core.actor_snapshots (pool_id,user_id,display_name,role,domain_label,is_active,membership_revision)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (pool_id,user_id) DO UPDATE SET display_name=EXCLUDED.display_name, role=EXCLUDED.role,
                domain_label=EXCLUDED.domain_label,is_active=EXCLUDED.is_active,membership_revision=EXCLUDED.membership_revision
            """, (pool_id, member.user_id, member.display_name, member.role.value, member.domain_label,
                  member.is_active, payload.membership_revision))
            if current:
                reservations.cancel_obsolete_runs(ctx)
                reservations.invalidate_operations(ctx)
            _event(ctx, "MEMBERSHIP_CHANGED", member.user_id, payload.membership_revision)
            return ActorSyncResponse(actor=member, requested_revision=payload.membership_revision,
                                     stored_revision=payload.membership_revision, applied=True)
        return ctx.mutate(payload, synchronize)


@router.get("/policy", response_model=PolicyView)
def get_policy(pool_id: UUID, request: Request):
    with access(request, pool_id) as ctx:
        return _policy(ctx)


@router.put("/policy", response_model=PolicyView)
def update_policy(pool_id: UUID, payload: PolicyUpdateRequest, request: Request):
    with access(request, pool_id, minimum="ADMIN") as ctx:
        def update():
            current = _policy(ctx)
            if current.revision != payload.expected_revision:
                raise DomainError(409, ErrorCode.REVISION_CONFLICT, "Policy revision changed")
            revision = current.revision + 1
            policy = Jsonb(payload.policy.model_dump(mode="json"))
            ctx.db.execute("""INSERT INTO core.pool_policy_revisions (pool_id,revision,policy,review_reuse,actor_id)
                              VALUES (%s,%s,%s,%s,%s)""", (pool_id, revision, policy, payload.review_reuse, ctx.actor))
            ctx.db.execute("UPDATE core.knowledge_pools SET automation_policy=%s WHERE pool_id=%s", (policy, pool_id))
            reservations.invalidate_operations(ctx)
            _event(ctx, "POLICY_CHANGED", str(pool_id), revision)
            return _policy(ctx)
        return ctx.mutate(payload, update)
