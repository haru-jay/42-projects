"""Assigned session-manager activity intake and delivery recovery."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from crewloom_core.api.access import DomainError, access, missing, mutation_key
from crewloom_core.api.pools import error
from crewloom_core.api.session_contract import error_responses, service_headers
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import activity


router = APIRouter(prefix="/internal/v1/pools/{pool_id}", responses=error_responses(401, 403, 404, 409, 422, 503))


@router.post("/events/agent-activity", status_code=202, response_model=s.EventQueuedResponse,
             operation_id="reportActivity", openapi_extra=service_headers("session-manager", keyed=True))
def report_activity(pool_id: UUID, payload: s.AgentActivityEvent, request: Request):
    with access(request, pool_id, service="session-manager", activity_session=payload.session_id) as ctx:
        key = mutation_key(request)
        task_id, pack_id = activity.confirmed_session(ctx, payload.session_id)
        if task_id != payload.task_node_id:
            raise missing()

        def enqueue():
            result = activity.enqueue(ctx, payload, key, pack_id)
            if isinstance(result, DomainError):
                return error(result.status, result.code, str(result))
            return result

        def replay(saved):
            if saved and "error_code" in saved:
                return saved
            receipt = activity.duplicate(ctx, payload, key)
            if not receipt:
                raise DomainError(409, s.ErrorCode.IDEMPOTENCY_CONFLICT, "Original response unavailable")
            return receipt

        return ctx.mutate(payload, enqueue, status=202, on_replay=replay, replay_without_body=True,
                          lookup_scope={"session_id": payload.session_id}, result_id_field="job_id",
                          canonical_path=f"/internal/v1/pools/{pool_id}/events/agent-activity")


@router.get("/sessions/{session_id}/activity-sequence", response_model=s.ActivitySequenceStatusView,
            response_model_exclude_unset=True, operation_id="getActivitySequence",
            openapi_extra=service_headers("session-manager"))
def activity_sequence(pool_id: UUID, session_id: s.Identifier, query: Annotated[s.ActivitySequenceQuery, Query()],
                      request: Request):
    with access(request, pool_id, service="session-manager", activity_session=session_id) as ctx:
        return activity.sequence_status(ctx, session_id, query)
