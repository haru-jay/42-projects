"""Operator status and explicit retries of failed derived work."""

from uuid import UUID

from fastapi import APIRouter, Request

from crewloom_core.api.access import DomainError, access
from crewloom_core.api.model_output import ModelOutputRoute
from crewloom_core.contracts.shared_schemas import ErrorCode, OperatorJobView
from crewloom_core.db import activity
from crewloom_core.worker import jobs

router = APIRouter(prefix="/internal/v1/pools/{pool_id}", route_class=ModelOutputRoute)


def _view(job):
    states = {"QUEUED": "QUEUED", "RUNNING": "PROCESSING", "READY": "SUCCEEDED", "FAILED": "FAILED_RETRYABLE"}
    if job["state"] not in states:
        raise DomainError(409, ErrorCode.REVISION_CONFLICT, "Job requires a policy decision")
    return OperatorJobView(
        job_id=job["job_id"],
        state=states[job["state"]],
        attempt_count=job["attempts"],
        last_error=job["error"],
    )


@router.get("/operator-jobs/{job_id}", response_model=OperatorJobView)
def status(request: Request, pool_id: UUID, job_id: UUID):
    with access(request, pool_id) as ctx:
        return activity.job_status(ctx, job_id) or _view(jobs.authorize(ctx, job_id))


@router.post("/operator-jobs/{job_id}/retry", response_model=OperatorJobView)
def retry(request: Request, pool_id: UUID, job_id: UUID):
    with access(request, pool_id, minimum="ADMIN") as ctx:
        return ctx.mutate(
            {},
            lambda: _view(jobs.retry(ctx, job_id)),
            on_replay=lambda saved: _view(jobs.authorize_retry(ctx, job_id)),
        )
