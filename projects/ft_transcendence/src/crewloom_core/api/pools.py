from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import JSONResponse
import psycopg

from crewloom_core.config import Settings
from crewloom_core.api.access import authenticate, database, delegation, forbidden, page_items
from crewloom_core.contracts.shared_schemas import ListQuery, PoolListResponse
from crewloom_core.contracts.shared_schemas import CreatePoolRequest, CreatePoolResponse, ErrorCode, ErrorResponse
from crewloom_core.db.pools import IdempotencyConflict, PoolInactive, provision_pool


router = APIRouter()


@router.get("/internal/v1/pools", response_model=PoolListResponse)
def list_pools(query: Annotated[ListQuery, Query()], request: Request):
    settings = Settings()
    caller = authenticate(request, settings)
    if caller not in ("service-api", "session-manager"):
        raise forbidden()
    actor = delegation(request)
    with database(settings, domain=True) as db:
        # A user can hold different roles and membership revisions in different projects.
        rows = db.execute("""
            SELECT p.pool_id,p.pool_revision,p.automation_policy,a.membership_revision FROM core.knowledge_pools p
            JOIN core.actor_snapshots a USING (pool_id) WHERE a.user_id=%s AND a.is_active AND p.lifecycle='ACTIVE'
            ORDER BY p.pool_id
        """, (actor.x_actor_user_id,)).fetchall()
    items = [CreatePoolResponse(pool_id=pid, pool_revision=rev, automation_policy=policy) for pid,rev,policy,_ in rows]
    scope = [caller, actor.x_actor_user_id, [(str(pid),rev,mrev) for pid,rev,_,mrev in rows]]
    return page_items(request, items, query, lambda item: item.pool_id, scope)


def error(status: int, code: ErrorCode, message: str, *, retryable: bool = False, details=None) -> JSONResponse:
    body = ErrorResponse(error_code=code, message=message, retryable=retryable, details=details)
    return JSONResponse(status_code=status, content=body.model_dump(mode="json"))


@router.post("/internal/v1/pools", status_code=201, response_model=CreatePoolResponse)
def create_pool(payload: CreatePoolRequest, request: Request, response: Response):
    settings = Settings()
    headers = request.headers
    if authenticate(request, settings) != "provisioning":
        return error(401, ErrorCode.UNAUTHENTICATED, "Invalid provisioning credential")
    if payload.org_id not in settings.provisioning_org_ids or any(h.startswith("x-actor-") for h in headers):
        return error(403, ErrorCode.FORBIDDEN, "Provisioning is not permitted for this request")

    key = headers.get("Idempotency-Key", "")
    if not key.strip() or len(key) > 128:
        return error(422, ErrorCode.VALIDATION_ERROR, "Valid Idempotency-Key required")
    member_ids = {member.user_id for member in payload.initial_members}
    if len(member_ids) != len(payload.initial_members):
        return error(422, ErrorCode.VALIDATION_ERROR, "Initial members must have distinct user IDs")

    if settings.database_url is None:
        return error(503, ErrorCode.TEMPORARY_UNAVAILABLE, "Pool storage is unavailable", retryable=True)
    try:
        with database(settings, domain=True) as db:
            status, pool = provision_pool(db, payload, key)
    except IdempotencyConflict:
        return error(409, ErrorCode.IDEMPOTENCY_CONFLICT, "Idempotency key was used with a different request")
    except PoolInactive:
        return error(409, ErrorCode.POOL_DELETING, "This project is deleting or has been deleted")
    except (psycopg.DataError, UnicodeEncodeError):
        return error(422, ErrorCode.VALIDATION_ERROR, "A request field cannot be stored")
    except (psycopg.OperationalError, psycopg.errors.UndefinedTable, psycopg.errors.InvalidSchemaName):
        return error(503, ErrorCode.TEMPORARY_UNAVAILABLE, "Pool storage is unavailable", retryable=True)
    response.status_code = status
    return pool
