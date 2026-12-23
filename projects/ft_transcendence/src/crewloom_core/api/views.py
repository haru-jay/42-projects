"""Role-filtered, read-time projections for the four visualization lenses."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from crewloom_core.api.access import access
from crewloom_core.api.model_output import ModelOutputRoute
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import views


router = APIRouter(prefix="/internal/v1/pools/{pool_id}", route_class=ModelOutputRoute)


@router.get("/views/task-board", response_model=s.TaskBoardView)
def task_board(pool_id: UUID, request: Request):
    with access(request, pool_id) as ctx:
        return views.task_board(ctx)


@router.get("/views/userflow-canvas", response_model=s.UserFlowCanvasView)
def userflow_canvas(pool_id: UUID, request: Request):
    with access(request, pool_id) as ctx:
        return views.canvas(ctx)


@router.patch("/views/userflow-canvas/layout", response_model=s.UserFlowCanvasView)
def update_layout(pool_id: UUID, request: Request, payload: s.CanvasLayoutPatch):
    with access(request, pool_id, "DEVELOPER") as ctx:
        return ctx.mutate(
            payload,
            lambda: views.update_layout(ctx, payload),
            lookup_scope={"node_ids": list(payload.positions)},
            on_replay=lambda _: views.replay_layout(ctx, payload),
        )


@router.get("/nodes/{node_id}/userflow-context", response_model=s.UserFlowContextView)
def userflow_context(pool_id: UUID, node_id: s.Identifier, request: Request):
    with access(request, pool_id) as ctx:
        return views.userflow_context(ctx, node_id)


@router.get("/views/domino", response_model=s.DominoImpactView)
def domino(pool_id: UUID, node_id: s.Identifier, request: Request):
    with access(request, pool_id) as ctx:
        return views.domino(ctx, node_id)


@router.get("/views/knowledge-graph", response_model=s.KnowledgeGraphView)
def knowledge_graph(pool_id: UUID, request: Request, limit: Annotated[int, Query(ge=1, le=200)] = 200):
    with access(request, pool_id) as ctx:
        return views.knowledge_graph(ctx, limit=limit)
