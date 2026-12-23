"""Pool-scoped task, schedule and requirements endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from crewloom_core.api.access import access
from crewloom_core.api.model_output import ModelOutputRoute
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import tasks


router = APIRouter(prefix="/internal/v1/pools/{pool_id}", route_class=ModelOutputRoute)
ListParams = Annotated[s.ListQuery, Query()]


@router.post("/tasks", response_model=s.TaskView, status_code=201)
def create_task(request: Request, pool_id: UUID, payload: s.TaskCreateRequest):
    with access(request, pool_id, minimum="DEVELOPER") as ctx:
        return ctx.mutate(payload, lambda: tasks.create_task(ctx, payload), status=201,
                          on_replay=lambda saved: tasks.authorize_task_replay(ctx, saved))


@router.get("/tasks", response_model=s.TaskListResponse)
def list_tasks(request: Request, pool_id: UUID, query: ListParams):
    with access(request, pool_id) as ctx:
        return tasks.task_list(ctx, query)


@router.get("/tasks/{task_id}", response_model=s.TaskView)
def get_task(request: Request, pool_id: UUID, task_id: s.Identifier):
    with access(request, pool_id) as ctx:
        return tasks.read_task(ctx, task_id)


@router.post("/tasks/{task_id}/lifecycle", response_model=s.TaskView)
def lifecycle(request: Request, pool_id: UUID, task_id: s.Identifier, payload: s.TaskLifecycleRequest):
    with access(request, pool_id, minimum="DEVELOPER") as ctx:
        return ctx.mutate(payload, lambda: tasks.lifecycle(ctx, task_id, payload),
                          on_replay=lambda saved: tasks.authorize_task_replay(ctx, saved))


@router.get("/tasks/{task_id}/requirements", response_model=s.TaskRequirementsView)
def get_requirements(request: Request, pool_id: UUID, task_id: s.Identifier):
    with access(request, pool_id) as ctx:
        return tasks.requirements(ctx, task_id)


@router.put("/tasks/{task_id}/requirements", response_model=s.TaskRequirementsView)
def set_requirements(request: Request, pool_id: UUID, task_id: s.Identifier, payload: s.TaskRequirementsUpdateRequest):
    minimum = "REVIEWER" if payload.state == "APPROVED" else "DEVELOPER"
    with access(request, pool_id, minimum=minimum) as ctx:
        return ctx.mutate(payload, lambda: tasks.update_requirements(ctx, task_id, payload),
                          on_replay=lambda saved: tasks.authorize_requirements_replay(ctx, saved))


@router.post("/tasks/{task_id}/planning-changes", response_model=s.PlanningChangeView, status_code=201)
def propose_plan(request: Request, pool_id: UUID, task_id: s.Identifier, payload: s.PlanningChangeRequest):
    with access(request, pool_id, minimum="DEVELOPER") as ctx:
        return ctx.mutate(payload, lambda: tasks.propose_planning(ctx, task_id, payload), status=201,
                          on_replay=lambda saved: tasks.authorize_planning_replay(ctx, saved))


@router.get("/planning-changes", response_model=s.PlanningChangeListResponse)
def list_plans(request: Request, pool_id: UUID, query: ListParams):
    with access(request, pool_id) as ctx:
        return tasks.planning_list(ctx, query)


@router.get("/planning-changes/{change_id}", response_model=s.PlanningChangeView)
def get_plan(request: Request, pool_id: UUID, change_id: UUID):
    with access(request, pool_id) as ctx:
        return tasks.planning_change(ctx, change_id)


@router.post("/planning-changes/{change_id}/decision", response_model=s.PlanningChangeView)
def decide_plan(request: Request, pool_id: UUID, change_id: UUID, payload: s.DecisionRequest):
    with access(request, pool_id, minimum="REVIEWER") as ctx:
        return ctx.mutate(payload, lambda: tasks.decide_planning(ctx, change_id, payload),
                          on_replay=lambda saved: tasks.authorize_planning_replay(ctx, saved))


@router.post("/task-proposals", response_model=s.TaskCreationProposalView, status_code=201)
def propose_task(request: Request, pool_id: UUID, payload: s.TaskCreationProposalRequest):
    with access(request, pool_id, minimum="DEVELOPER") as ctx:
        return ctx.mutate(payload, lambda: tasks.propose_creation(ctx, payload), status=201,
                          on_replay=lambda saved: tasks.authorize_creation_replay(ctx, saved))


@router.get("/task-proposals", response_model=s.TaskCreationProposalListResponse)
def list_task_proposals(request: Request, pool_id: UUID, query: ListParams):
    with access(request, pool_id) as ctx:
        return tasks.creation_list(ctx, query)


@router.post("/task-proposals/{proposal_id}/decision", response_model=s.TaskCreationProposalView)
def decide_task(request: Request, pool_id: UUID, proposal_id: UUID, payload: s.DecisionRequest):
    with access(request, pool_id, minimum="REVIEWER") as ctx:
        return ctx.mutate(payload, lambda: tasks.decide_creation(ctx, proposal_id, payload),
                          on_replay=lambda saved: tasks.authorize_creation_replay(ctx, saved))


@router.post("/milestones", response_model=s.MilestoneView, status_code=201)
def create_milestone(request: Request, pool_id: UUID, payload: s.MilestoneCreateRequest):
    with access(request, pool_id, minimum="DEVELOPER") as ctx:
        return ctx.mutate(payload, lambda: tasks.write_milestone(ctx, payload), status=201,
                          on_replay=lambda saved: tasks.authorize_milestone_replay(ctx, saved))


@router.get("/milestones", response_model=s.MilestoneListResponse)
def list_milestones(request: Request, pool_id: UUID, query: ListParams):
    with access(request, pool_id) as ctx:
        return tasks.milestone_list(ctx, query)


@router.put("/milestones/{milestone_id}", response_model=s.MilestoneView)
def update_milestone(request: Request, pool_id: UUID, milestone_id: UUID, payload: s.MilestoneUpdateRequest):
    with access(request, pool_id, minimum="DEVELOPER") as ctx:
        return ctx.mutate(payload, lambda: tasks.write_milestone(ctx, payload, milestone_id),
                          on_replay=lambda saved: tasks.authorize_milestone_replay(ctx, saved))
