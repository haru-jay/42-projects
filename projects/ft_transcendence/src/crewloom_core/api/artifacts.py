from uuid import UUID

from fastapi import APIRouter, Request

from crewloom_core.api.access import access
from crewloom_core.api.model_output import ModelOutputRoute
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import artifacts


router = APIRouter(prefix="/internal/v1/pools/{pool_id}", route_class=ModelOutputRoute)


@router.post("/artifacts", status_code=201, response_model=s.ArtifactView)
def register(pool_id: UUID, payload: s.ArtifactRegisterRequest, request: Request):
    with access(request, pool_id, service="worker", artifact_service=True, inactive_access="drain") as ctx:
        if ctx.lifecycle != "ACTIVE":
            artifacts.require_drain_target(ctx, payload)
        return ctx.mutate(payload, lambda: artifacts.register(ctx, payload), status=201)


@router.get("/artifacts/{artifact_id}", response_model=s.ArtifactView)
def get_artifact(pool_id: UUID, artifact_id: str, request: Request):
    with access(request, pool_id) as ctx:
        return artifacts.view(ctx, artifact_id)


@router.post("/redaction-scans", response_model=s.RedactionReportView)
def scan(pool_id: UUID, payload: s.RedactionScanRequest, request: Request):
    with access(request, pool_id, service="worker", artifact_service=True) as ctx:
        def current_report():
            return artifacts.scan(ctx, payload.artifact_id)

        return ctx.mutate(payload, current_report, on_replay=lambda _: current_report())


@router.get("/redaction-reports/{report_id}", response_model=s.RedactionReportView)
def report(pool_id: UUID, report_id: UUID, request: Request):
    with access(request, pool_id) as ctx:
        return artifacts.read_report(ctx, report_id)
