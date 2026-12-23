"""Internal readiness and authenticated backup control."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
import psycopg

from crewloom_core.api.access import DomainError, authenticate, database, forbidden, missing
from crewloom_core.api.session_contract import error_responses, service_headers
from crewloom_core.config import Settings
from crewloom_core.contracts.shared_schemas import ContractModel, ErrorCode
from crewloom_core.db import operations


router = APIRouter()
BACKUPS = "/internal/ops/backups/{backup_id}"
BACKUP_HEADERS = service_headers("backup")


class Ready(ContractModel):
    status: Literal["ready"]


class Unavailable(ContractModel):
    status: Literal["unavailable"]


class ActiveBackup(ContractModel):
    backup_id: UUID
    state: Literal["DRAINING", "QUIESCED"]
    api_quiesced: bool
    worker_quiesced: bool
    active_api_transactions: int
    active_worker_transactions: int


class ResumedBackup(ContractModel):
    backup_id: UUID
    state: Literal["RESUMED"]


@router.get("/readyz", response_model=Ready, responses={503: {"model": Unavailable}})
def readiness():
    try:
        with database(Settings()) as db:
            operations.require_schema(db)
            if not operations.active_backup(db):
                return {"status": "ready"}
    except (DomainError, operations.SchemaUnavailable, psycopg.Error):
        pass
    return JSONResponse(status_code=503, content={"status": "unavailable"})


def backup_settings(request):
    settings = Settings()
    authenticate(request, settings, backup=True)
    if any(key.startswith("x-actor-") for key in request.headers):
        raise forbidden()
    return settings


def control_lock(db):
    db.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
    db.execute("SELECT pg_advisory_xact_lock(%s,%s)", (operations.LOCK_NAMESPACE, operations.BACKUP_CONTROL))
    operations.require_schema(db)


@router.put(BACKUPS + "/quiesce", response_model=ActiveBackup | ResumedBackup,
            responses=error_responses(401, 403, 409, 422, 503), openapi_extra=BACKUP_HEADERS)
def quiesce(backup_id: UUID, request: Request):
    settings = backup_settings(request)
    with database(settings) as db:
        control_lock(db)
        current = operations.active_backup(db)
        if current and current != backup_id:
            raise DomainError(409, ErrorCode.RESULT_CONFLICT, "Another backup is active")
        db.execute("INSERT INTO core.backup_requests(backup_id) VALUES (%s) ON CONFLICT DO NOTHING", (backup_id,))
    # Only declare a fence after its transaction commits and other connections can see it.
    return status(backup_id, request)


@router.get(BACKUPS + "/status", response_model=ActiveBackup | ResumedBackup,
            responses=error_responses(401, 403, 404, 422, 503), openapi_extra=BACKUP_HEADERS)
def status(backup_id: UUID, request: Request):
    settings = backup_settings(request)
    with database(settings) as db:
        control_lock(db)
        result = operations.backup_status(db, backup_id, settings.worker_instance_ids)
        if result is None:
            raise missing()
        return result


@router.put(BACKUPS + "/resume", response_model=ResumedBackup,
            responses=error_responses(401, 403, 404, 422, 503), openapi_extra=BACKUP_HEADERS)
def resume(backup_id: UUID, request: Request):
    settings = backup_settings(request)
    with database(settings) as db:
        control_lock(db)
        row = db.execute("SELECT resumed_at FROM core.backup_requests WHERE backup_id=%s", (backup_id,)).fetchone()
        if row is None:
            raise missing()
        if row[0] is None:
            db.execute("UPDATE core.backup_requests SET resumed_at=clock_timestamp() WHERE backup_id=%s", (backup_id,))
        return {"backup_id": str(backup_id), "state": "RESUMED"}


def install_operations(app):
    app.include_router(router)
