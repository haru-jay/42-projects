"""Pool-scoped verification execution and evidence endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response

from crewloom_core.api.access import access, forbidden, service_access
from crewloom_core.api.session_contract import error_responses, service_headers
from crewloom_core.api.model_output import ModelOutputRoute
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import runs

router = APIRouter(prefix="/internal/v1/pools/{pool_id}", route_class=ModelOutputRoute)
BASE = "/verification-runs"


def _recheck(operation):
    def check(saved):
        operation()

    return check


@router.post(BASE, status_code=202, response_model=s.VerificationRunView)
def create(pool_id: UUID, payload: s.VerificationRunRequest, request: Request):
    with access(request, pool_id, minimum="DEVELOPER", delegated_caller="service-api") as ctx:

        def replay(saved):
            runs.read_run(ctx, saved["run_id"])

        return ctx.mutate(payload, lambda: runs.create(ctx, payload), status=202,
                          on_replay=replay, result_id_field="run_id", creation_collection="verification-runs")


@router.get(BASE, response_model=s.VerificationRunListResponse)
def list_runs(pool_id: UUID, query: Annotated[s.ListQuery, Query()], request: Request):
    with access(request, pool_id) as ctx:
        return runs.list_runs(ctx, query)


@router.get(BASE + "/{run_id}", response_model=s.VerificationRunView)
def get(pool_id: UUID, run_id: UUID, request: Request):
    with service_access(request, pool_id, "execution-read", allow_user=True, inactive_access="drain") as ctx:
        ctx.require_resource(run_id)
        return runs.read_run(ctx, run_id)


@router.get(BASE + "/{run_id}/results", response_model=s.VerificationResultsView,
            response_model_exclude_none=True, openapi_extra=service_headers("service-api", delegated=True),
            responses=error_responses(401, 403, 404, 409, 422, 503))
def results(pool_id: UUID, run_id: UUID, request: Request):
    with access(request, pool_id, delegated_caller="service-api") as ctx:
        return runs.read_results(ctx, run_id)


@router.get(BASE + "/{run_id}/artifacts/{artifact_id}/content", response_class=Response,
            openapi_extra=service_headers("service-api", delegated=True),
            responses={200: {"content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}},
                       **error_responses(401, 403, 404, 409, 422, 503)})
def content(pool_id: UUID, run_id: UUID, artifact_id: str, request: Request, check_id: str | None = None):
    """Supply check_id for check evidence. Omit it for the run's test log."""
    with access(request, pool_id, minimum="DEVELOPER", delegated_caller="service-api") as ctx:
        if request.state.model_output:
            raise forbidden()
        data = runs.read_content(ctx, run_id, artifact_id, check_id)
        return Response(data, media_type="application/octet-stream",
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.get(BASE + "/{run_id}/stamp", response_model=s.VerificationStamp | s.LegacyVerificationStamp)
def stamp(pool_id: UUID, run_id: UUID, request: Request):
    with access(request, pool_id, delegated_caller="service-api") as ctx:
        return runs.read_stamp(ctx, run_id)


@router.post(BASE + "/{run_id}/bind-candidate", response_model=s.VerificationRunView)
def bind(pool_id: UUID, run_id: UUID, payload: s.CandidateBindingRequest, request: Request):
    with service_access(request, pool_id, "candidate-bind") as ctx:
        ctx.require_resource(run_id)
        return ctx.mutate(
            payload,
            lambda: runs.bind(ctx, run_id, payload),
            on_replay=_recheck(lambda: runs.read_run(ctx, run_id)),
        )


@router.post(BASE + "/{run_id}/runner-assignment", response_model=s.RunnerAssignmentView)
def assign(pool_id: UUID, run_id: UUID, payload: s.RunnerAssignmentRequest, request: Request):
    with service_access(request, pool_id, "run-coordinate") as ctx:
        ctx.require_resource(run_id)
        runs.require_assignable_controller(ctx, run_id, payload.runner_principal)
        return ctx.mutate(
            payload,
            lambda: runs.assign(ctx, run_id, payload),
            on_replay=_recheck(lambda: runs.assignment(ctx, run_id)),
        )


@router.get(BASE + "/{run_id}/runner-assignment", response_model=s.RunnerAssignmentView)
def assignment(pool_id: UUID, run_id: UUID, request: Request):
    with service_access(request, pool_id, ("run-coordinate", "runner-control")) as ctx:
        ctx.require_resource(run_id)
        coordinator = "run-coordinate" in ctx.settings.phase_b_credentials[ctx.service_identity].capabilities
        return runs.assignment(ctx, run_id, controller=not coordinator)


@router.post(BASE + "/{run_id}/start", response_model=s.VerificationRunView)
def start(pool_id: UUID, run_id: UUID, payload: s.VerificationRunStartRequest, request: Request):
    with service_access(request, pool_id, "runner-control") as ctx:
        ctx.require_resource(run_id)
        return ctx.mutate(
            payload,
            lambda: runs.start(ctx, run_id, payload),
            on_replay=_recheck(lambda: runs.assignment(ctx, run_id, controller=True)),
        )


@router.put(BASE + "/{run_id}/result", response_model=s.VerificationRunView)
def result(
    pool_id: UUID,
    run_id: UUID,
    payload: s.TrustedVerificationResult | s.PreStartFailureResult,
    request: Request,
):
    with service_access(request, pool_id, "runner-control", inactive_access="drain") as ctx:
        ctx.require_resource(run_id)
        return ctx.mutate(
            payload,
            lambda: runs.submit_result(ctx, run_id, payload),
            on_replay=_recheck(lambda: runs.assignment(ctx, run_id, controller=True)),
        )


@router.post(BASE + "/{run_id}/cancel", response_model=s.VerificationRunView)
def cancel(pool_id: UUID, run_id: UUID, payload: s.VerificationRunCancelRequest, request: Request):
    with service_access(request, pool_id, "run-coordinate", allow_user=True, inactive_access="drain") as ctx:
        ctx.require_resource(run_id)
        return ctx.mutate(
            payload,
            lambda: runs.cancel(ctx, run_id, payload),
            on_replay=_recheck(lambda: runs.authorize_cancel(ctx, run_id)),
        )


@router.post(BASE + "/{run_id}/manual-evidence", response_model=s.ManualEvidenceView)
def manual(pool_id: UUID, run_id: UUID, payload: s.ManualEvidenceRequest, request: Request):
    with access(request, pool_id, minimum="REVIEWER") as ctx:
        return ctx.mutate(
            payload.model_dump(mode="json", exclude_none=True),
            lambda: runs.manual(ctx, run_id, payload),
            on_replay=_recheck(lambda: runs.read_run(ctx, run_id)),
        )
