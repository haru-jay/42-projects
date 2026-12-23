"""Session-manager's read-only, developer-delegated task change classification."""
from uuid import UUID

from fastapi import APIRouter, Request

from crewloom_core.api.access import access, mutation_key
from crewloom_core.api.model_output import ModelOutputRoute
from crewloom_core.api.session_contract import error_responses, service_headers
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import change_relevance


router = APIRouter(prefix="/internal/v1/pools/{pool_id}", route_class=ModelOutputRoute,
                   responses=error_responses(401, 403, 404, 409, 422, 503))


@router.post("/tasks/{task_node_id}/change-relevance", response_model=s.TaskChangeRelevanceView,
             operation_id="classifyTaskChange", openapi_extra=service_headers("session-manager", keyed=True, delegated=True))
def classify_task_change(request: Request, pool_id: UUID, task_node_id: s.Identifier,
                         payload: s.TaskChangeRelevanceRequest):
    with access(request, pool_id, "DEVELOPER", delegated_caller="session-manager", snapshot_read=True) as ctx:
        mutation_key(request)
        return change_relevance.classify(ctx, task_node_id, payload)
