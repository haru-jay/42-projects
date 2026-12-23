"""Authorize and run one pool-scoped operation in one PostgreSQL transaction."""

import base64
from contextlib import contextmanager
from dataclasses import dataclass, replace
import hashlib
import hmac
import json
from uuid import UUID

from fastapi import Request
from fastapi.responses import JSONResponse
import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ValidationError

from crewloom_core.config import Settings
from crewloom_core.db import operations
from crewloom_core.contracts.shared_schemas import ErrorCode, InternalCallerHeaders, canonical_hash


ROLES = ("GUEST", "DEVELOPER", "REVIEWER", "ADMIN", "OWNER")
ASSIGNMENT_CAPABILITIES = frozenset({
    "execution-read", "run-coordinate", "candidate-bind", "runner-control",
    "integration-read", "integration-write", "recovery-evidence",
})
SESSION_WRITES = frozenset({
    "/proposals", "/task-proposals", "/tasks/{task_id}/planning-changes", "/reviews",
    "/rag/query", "/tasks/{task_node_id}/change-relevance",
    "/context-packs/compile", "/context-packs/{pack_id}/refresh", "/context-packs/confirm-transition",
})


def role_allows(actual: str, required: str) -> bool:
    return ROLES.index(actual) >= ROLES.index(required)


class DomainError(Exception):
    def __init__(self, status: int, code: ErrorCode, message: str, retryable: bool = False, *, details=None):
        super().__init__(message)
        self.status, self.code, self.retryable = status, code, retryable
        self.details = details


def missing():
    return DomainError(404, ErrorCode.NOT_FOUND, "Resource not found")


def forbidden():
    return DomainError(403, ErrorCode.FORBIDDEN, "Operation is not permitted")


def require_service_pool(db, pool_id, principal):
    if not db.execute("""
        SELECT 1 FROM core.service_pool_assignments WHERE pool_id=%s AND principal=%s
    """, (pool_id, principal)).fetchone():
        raise forbidden()


def require_pool_repository(db, pool_id, repository_id):
    if not db.execute("""
        SELECT 1 FROM core.repositories WHERE pool_id=%s AND repository_id=%s
    """, (pool_id, repository_id)).fetchone():
        raise missing()


def require_activity_session(settings, pool_id, session_id):
    if session_id not in settings.session_manager_sessions.get(pool_id, ()):
        raise forbidden()


def mutation_key(request):
    key = request.headers.get("Idempotency-Key", "")
    if not key.strip() or len(key) > 128:
        raise DomainError(422, ErrorCode.VALIDATION_ERROR, "Valid Idempotency-Key required")
    return key


def _json(value):
    return value.model_dump(mode="json") if isinstance(value, BaseModel) else value


def authenticate(request, settings, *, backup=False):
    supplied = request.headers.get("X-Internal-Service-Key", "").encode()
    credentials = {
        "service-api": settings.service_key_service_api, "session-manager": settings.service_key_session_manager,
        "membership-sync": settings.service_key_membership_sync, "repository-adapter": settings.service_key_repository_adapter,
        "worker": settings.service_key_worker, "provisioning": settings.service_key_provisioning,
        "backup": settings.service_key_backup,
    }
    credentials.update({f"phase-b:{name}": grant.key for name, grant in settings.phase_b_credentials.items()})
    matches = [name for name, secret in credentials.items()
               if secret and supplied and hmac.compare_digest(supplied, secret.get_secret_value().encode())]
    if len(matches) != 1:
        raise DomainError(401, ErrorCode.UNAUTHENTICATED, "Invalid service credential")
    if (matches[0] == "backup") != backup:
        raise forbidden()
    rid = request.headers.get("X-Request-Id", "")
    if not rid.strip() or len(rid) > 128:
        raise DomainError(422, ErrorCode.VALIDATION_ERROR, "Valid X-Request-Id required")
    return matches[0]


def delegation(request):
    names = ("X-Internal-Service-Key", "X-Request-Id", "X-Actor-User-Id", "X-Actor-Role", "X-Actor-Membership-Revision")
    try:
        return InternalCallerHeaders.model_validate({n: request.headers[n] for n in names if n in request.headers})
    except ValidationError:
        raise DomainError(401, ErrorCode.UNAUTHENTICATED, "Valid actor delegation required") from None


@contextmanager
def database(settings, *, domain=False, snapshot_read=False):
    if not settings.database_url:
        raise DomainError(503, ErrorCode.TEMPORARY_UNAVAILABLE, "Storage unavailable", True)
    try:
        with psycopg.connect(settings.database_url.get_secret_value(), connect_timeout=5) as db:
            if snapshot_read:
                # Establish admission before this read-only snapshot can observe an older backup state.
                if operations.active_backup(db):
                    raise DomainError(503, ErrorCode.TEMPORARY_UNAVAILABLE, "Backup in progress", True)
                db.execute("SELECT pg_advisory_lock_shared(%s,%s)", (operations.LOCK_NAMESPACE, operations.API))
                db.commit()
                db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            elif domain:
                db.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
            operations.protect_worker_transaction(db)
            if domain and operations.admit(db, operations.API):
                raise DomainError(503, ErrorCode.TEMPORARY_UNAVAILABLE, "Backup in progress", True)
            yield db
    except (psycopg.DataError, UnicodeEncodeError):
        raise DomainError(422, ErrorCode.VALIDATION_ERROR, "Invalid field value") from None
    except (operations.SchemaUnavailable, psycopg.OperationalError, psycopg.errors.UndefinedTable,
            psycopg.errors.InvalidSchemaName, psycopg.errors.InsufficientPrivilege):
        raise DomainError(503, ErrorCode.TEMPORARY_UNAVAILABLE, "Storage unavailable", True) from None


@dataclass
class PoolAccess:
    db: psycopg.Connection
    request: Request
    pool_id: UUID
    actor: str
    role: str
    principal: str
    pool_revision: int
    settings: Settings
    other_role: str | None = None
    service_identity: str | None = None
    lifecycle: str = "ACTIVE"

    def require_repository(self, repository_id):
        if self.service_identity is not None:
            require_pool_repository(self.db, self.pool_id, repository_id)

    def require_resource(self, resource_id):
        if self.service_identity is not None:
            grant = self.settings.phase_b_credentials[self.service_identity]
            if str(resource_id) not in grant.resource_ids:
                raise forbidden()

    def as_user(self, user_id, minimum="GUEST", *, expected_revision=None):
        member = self.db.execute("""
            SELECT role,membership_revision FROM core.actor_snapshots WHERE pool_id=%s AND user_id=%s AND is_active
        """, (self.pool_id, user_id)).fetchone()
        if not member or not role_allows(member[0], minimum):
            raise forbidden()
        if expected_revision is not None and member[1] != expected_revision:
            raise DomainError(403, ErrorCode.ACTOR_CONTEXT_STALE, "Requester delegation has changed")
        return replace(self, actor=user_id, role=member[0], service_identity=None)

    def creation_record_path(self, collection, key, request_path):
        canonical = f"/internal/v1/pools/{self.pool_id}/{collection}"
        # Earlier versions stored the pool UUID as spelled in the incoming URL.
        # Keep exact legacy receipts reachable and use one canonical path for new keys.
        stored = self.db.execute("""
            SELECT canonical_path FROM core.idempotency_records
             WHERE scope_key=%s AND principal=%s AND method='POST' AND idempotency_key=%s
               AND canonical_path ~ %s
             ORDER BY (canonical_path=%s) DESC, (canonical_path=%s) DESC, created_at, canonical_path
             LIMIT 1
        """, (str(self.pool_id), self.principal, key, f"^/internal/v1/pools/[^/]+/{collection}$",
              request_path, canonical)).fetchone()
        return stored[0] if stored else canonical

    def mutate(self, payload, operation, *, status=200, on_replay=None, lookup_scope=None,
               result_id_field=None, replay_without_body=False, canonical_path=None, creation_collection=None):
        key = mutation_key(self.request)
        if creation_collection:
            canonical_path = self.creation_record_path(creation_collection, key, self.request.url.path)
        identity = (str(self.pool_id), self.principal, self.request.method, canonical_path or self.request.url.path, key)
        digest = canonical_hash(_json(payload))
        saved = self.db.execute("""
            SELECT request_hash, response_status, response_body FROM core.idempotency_records
            WHERE (scope_key, principal, method, canonical_path, idempotency_key) = (%s,%s,%s,%s,%s)
        """, identity).fetchone()
        if saved:
            saved_hash, saved_status, body = saved
            if digest != saved_hash:
                raise DomainError(409, ErrorCode.IDEMPOTENCY_CONFLICT, "Key already used for a different request")
            if body is None and not (replay_without_body and on_replay):
                raise DomainError(409, ErrorCode.IDEMPOTENCY_CONFLICT,
                                  "The original response is unavailable. Look up the idempotency record.")
            if on_replay:
                fresh = on_replay(body)
                if fresh is not None:
                    body = _json(fresh)
            return JSONResponse(body, status_code=saved_status)
        result = operation()
        if isinstance(result, JSONResponse):
            status, body = result.status_code, json.loads(result.body)
        else:
            body = _json(result)
        if getattr(self.request.state, "model_output", False):
            # Reject an unpublishable tool result while its mutation can still be rolled back.
            from crewloom_core.api.model_output import project
            project(body)
        self.db.execute("UPDATE core.knowledge_pools SET pool_revision=pool_revision+1 WHERE pool_id=%s", (self.pool_id,))
        self.db.execute("""
            INSERT INTO core.idempotency_records
              (scope_key,principal,method,canonical_path,idempotency_key,request_hash,status,response_status,response_body,
               completed_at,full_response_expires_at,minimal_record_expires_at,lookup_scope,result_resource_id)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,statement_timestamp(),
                    statement_timestamp()+interval '720 hours',statement_timestamp()+interval '2160 hours',%s,%s)
        """, (*identity, digest, "FAILED" if status >= 400 else "COMPLETED", status, Jsonb(body),
              Jsonb(lookup_scope) if lookup_scope is not None else None,
              body.get(result_id_field) if result_id_field else None))
        return JSONResponse(body, status_code=status)

    def page(self, items, query, *, key):
        """Continue after the last visible item; bind the cursor to filters, actor and pool epoch."""
        scope = [str(self.pool_id), self.principal, self.role, self.pool_revision]
        return page_items(self.request, items, query, key, scope)


def page_items(request, items, query, key, scope):
    items = list(items)
    options = query.model_dump(mode="json", exclude={"cursor"})
    scope = canonical_hash([scope, request.url.path, options])
    secret = request.headers["X-Internal-Service-Key"].encode()
    def signature(anchor):
        return hmac.new(secret, json.dumps([scope, anchor]).encode(), hashlib.sha256).hexdigest()
    start = 0
    if query.cursor is not None:
        try:
            # Older encoders escape each non-BMP character as a 12-byte surrogate pair.
            if len(query.cursor) > 4096:
                raise ValueError
            anchor, mac = json.loads(base64.urlsafe_b64decode(query.cursor.encode()))
            if not isinstance(anchor, str) or not hmac.compare_digest(signature(anchor), mac):
                raise ValueError
            start = next(i + 1 for i, item in enumerate(items) if str(key(item)) == anchor)
        except (ValueError, TypeError, StopIteration):
            raise DomainError(409, ErrorCode.CURSOR_EXPIRED, "List cursor expired") from None
    segment = items[start:start + query.limit]
    more = start + len(segment) < len(items)
    cursor = None
    if more:
        anchor = str(key(segment[-1]))
        cursor = base64.urlsafe_b64encode(json.dumps([anchor, signature(anchor)], ensure_ascii=False).encode()).decode()
    return {"items": segment, "has_more": more, "next_cursor": cursor}


@contextmanager
def access(request: Request, pool_id: UUID, minimum="GUEST", *, service=None, other_pool_id=None,
           repository_id=None, artifact_service=False, capability=None, allow_user=False,
           snapshot_read=False, inactive_access=None, evidence_database=False, delegated_caller=None, activity_session=None):
    settings = Settings()
    caller = authenticate(request, settings)
    identity = None
    needs_assignments = False
    if capability is not None and caller.startswith("phase-b:"):
        identity = caller.removeprefix("phase-b:")
        grant = settings.phase_b_credentials[identity]
        requested = {capability} if isinstance(capability, str) else set(capability)
        if (not requested.intersection(grant.capabilities)
                or any(k.startswith("x-actor-") for k in request.headers)):
            raise forbidden()
        needs_assignments = bool(requested.intersection(ASSIGNMENT_CAPABILITIES))
        actor = None
    elif capability is not None and not allow_user and not service:
        raise forbidden()
    elif service:
        if caller not in ((service,) if isinstance(service, str) else service) or any(
                k.startswith("x-actor-") for k in request.headers):
            raise forbidden()
        if activity_session is not None:
            require_activity_session(settings, pool_id, activity_session)
        actor = None
    else:
        if delegated_caller is not None and caller != delegated_caller:
            raise forbidden()
        if caller not in ("service-api", "session-manager"):
            raise forbidden()
        request.state.model_output = caller == "session-manager" or request.headers.get("X-Model-Output") == "1"
        if request.state.model_output and request.method not in ("GET", "HEAD"):
            path = request.scope["route"].path.removeprefix("/internal/v1/pools/{pool_id}")
            if request.method != "POST" or path not in SESSION_WRITES:
                raise forbidden()
        actor = delegation(request)
    if artifact_service and caller != "worker":
        raise forbidden()
    connection_settings = settings
    if evidence_database:
        connection_settings = settings.model_copy(update={"database_url": settings.deletion_coordinator_database_url})
    with database(connection_settings, domain=True, snapshot_read=snapshot_read) as db:
        pool_id = UUID(str(pool_id))
        ids = {pool_id}
        if other_pool_id is not None:
            ids.add(UUID(str(other_pool_id)))
        # The lock order also applies to cross-pool copies. Auth and replay share the same snapshot.
        write = request.method not in ("GET", "HEAD")
        query = "SELECT pool_id,org_id,lifecycle,pool_revision FROM core.knowledge_pools WHERE pool_id=ANY(%s) ORDER BY pool_id"
        lock = "" if snapshot_read else (" FOR UPDATE" if write else " FOR SHARE")
        rows = db.execute(query + lock, (list(ids),)).fetchall()
        if len(rows) != len(ids) or len({row[1] for row in rows}) != 1:
            raise missing()
        pool = next(row for row in rows if row[0] == pool_id)
        if identity is not None or caller in ("worker", "repository-adapter"):
            require_service_pool(db, pool_id, "worker:artifacts" if artifact_service else caller)
        if pool[2] == "DELETED" and (actor or inactive_access != "tombstone"):
            raise missing()
        if needs_assignments:
            try:
                settings = settings.with_current_assignments()
            except (OSError, ValidationError):
                raise DomainError(503, ErrorCode.TEMPORARY_UNAVAILABLE, "Service assignments unavailable", True) from None
            if not settings.phase_b_credentials[identity].resource_ids:
                raise forbidden()
        if actor:
            roles = {}
            for pid, _, _, _ in rows:
                member = db.execute("SELECT role,is_active,membership_revision FROM core.actor_snapshots WHERE pool_id=%s AND user_id=%s",
                                    (pid, actor.x_actor_user_id)).fetchone()
                if pid == pool_id and (not member or member[2] < actor.x_actor_membership_revision):
                    raise DomainError(409, ErrorCode.MEMBERSHIP_NOT_SYNCED, "Membership revision has not arrived", True)
                if pid == pool_id and member[2] > actor.x_actor_membership_revision:
                    raise DomainError(403, ErrorCode.ACTOR_CONTEXT_STALE, "Refresh actor context")
                if not member or not member[1]:
                    raise forbidden()
                if pid == pool_id and member[0] != actor.x_actor_role:
                    raise forbidden()
                roles[pid] = member[0]
            if not role_allows(roles[pool_id], minimum):
                raise forbidden()
            ctx = PoolAccess(db, request, pool_id, actor.x_actor_user_id, roles[pool_id],
                             f"{caller}:{actor.x_actor_user_id}", pool[3], settings,
                             roles.get(UUID(str(other_pool_id))) if other_pool_id is not None else None)
        else:
            if caller == "provisioning" and pool[1] not in settings.provisioning_org_ids:
                raise missing()
            if caller == "membership-sync" and pool[1] not in settings.membership_sync_org_ids:
                raise forbidden()
            if caller in ("worker", "repository-adapter") and not artifact_service:
                require_pool_repository(db, pool_id, repository_id)
            ctx = PoolAccess(db, request, pool_id, identity or caller, "GUEST", caller, pool[3], settings,
                             service_identity=identity)
        ctx.lifecycle = pool[2]
        if any(row[2] != "ACTIVE" for row in rows):
            permitted = inactive_access in ("deletion", "tombstone", "membership") and len(rows) == 1
            if not permitted and len(rows) == 1 and pool[2] == "DELETING":
                phase = db.execute("""
                    SELECT state,retain_until > clock_timestamp() FROM core.pool_deletions WHERE pool_id=%s
                """, (pool_id,)).fetchone()
                if phase:
                    permitted = ((inactive_access == "drain" and phase[0] in ("DRAINING","WAITING_RECOVERY"))
                                 or (not write and actor and phase[0] == "RETENTION" and phase[1]))
            if not permitted:
                raise DomainError(409, ErrorCode.POOL_DELETING, "Pool is inactive")
        if snapshot_read:
            db.execute("SELECT core.pool_content_lock(%s,false)", (pool_id,))
            def check_snapshot():
                with database(settings) as live:
                    row = live.execute("SELECT pool_revision,lifecycle FROM core.knowledge_pools WHERE pool_id=%s",
                                       (pool_id,)).fetchone()
                if not row or row != (ctx.pool_revision, "ACTIVE"):
                    raise DomainError(409, ErrorCode.REVISION_CONFLICT, "Knowledge or access changed during query", True)
            request.state.before_model_call = check_snapshot
        yield ctx
        if snapshot_read:
            check_snapshot()


def service_access(request, pool_id, capability, *, allow_user=False, minimum="GUEST", inactive_access=None):
    return access(request, pool_id, minimum, capability=capability, allow_user=allow_user,
                  inactive_access=inactive_access)
