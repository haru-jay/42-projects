"""Human decisions on test suites and task verification plans."""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from crewloom_core.api.access import access
from crewloom_core.api.model_output import ModelOutputRoute
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import verification as store
from crewloom_core.db.execution_access import input_reader


router = APIRouter(prefix="/internal/v1/pools/{pool_id}", route_class=ModelOutputRoute)


@router.post("/test-suites", response_model=s.TestSuiteView, status_code=201)
def create_suite(pool_id: UUID, payload: s.TestSuiteCreateRequest, request: Request):
    with access(request, pool_id, minimum="DEVELOPER") as ctx:
        return ctx.mutate(payload, lambda: store.create_suite(ctx, payload), status=201)


@router.get("/test-suites", response_model=s.TestSuiteListResponse)
def list_suites(pool_id: UUID, query: Annotated[s.ListQuery, Query()], request: Request):
    with access(request, pool_id) as ctx:
        return store.list_suites(ctx, query)


@router.get("/test-suites/protected-environment-digests", response_model=s.ProtectedEnvironmentDigestPage)
def protected_digests(pool_id: UUID, query: Annotated[s.CursorPageQuery, Query()], request: Request):
    with access(request, pool_id, capability="environment-digest-read") as ctx:
        return store.protected_digests(ctx, query)


@router.get("/test-suites/{suite_id}", response_model=s.TestSuiteView)
def read_suite(pool_id: UUID, suite_id: UUID, request: Request):
    with access(request, pool_id, capability="execution-read", allow_user=True) as ctx:
        return store.read_suite(input_reader(ctx, "suite", suite_id), suite_id)


@router.post("/test-suites/{suite_id}/decision", response_model=s.TestSuiteView)
def decide_suite(pool_id: UUID, suite_id: UUID, payload: s.DecisionRequest, request: Request):
    with access(request, pool_id, minimum="REVIEWER") as ctx:
        return ctx.mutate(payload, lambda: store.decide_suite(ctx, suite_id, payload))


def _authorize_plan_replay(ctx, saved):
    # Preserve the response from the original transaction after checking today's source ACLs.
    store.read_plan(ctx, saved["plan_id"])


@router.post("/verification-plans", response_model=s.VerificationPlanView, status_code=201)
def create_plan(pool_id: UUID, payload: s.VerificationPlanCreateRequest, request: Request):
    with access(request, pool_id, minimum="DEVELOPER") as ctx:
        return ctx.mutate(payload, lambda: store.create_plan(ctx, payload), status=201,
                          on_replay=lambda saved: _authorize_plan_replay(ctx, saved))


@router.get("/verification-plans", response_model=s.VerificationPlanListResponse)
def list_plans(pool_id: UUID, query: Annotated[s.VerificationPlanListQuery, Query()], request: Request):
    with access(request, pool_id) as ctx:
        return store.list_plans(ctx, query)


@router.get("/verification-plans/{plan_id}", response_model=s.VerificationPlanView)
def read_plan(pool_id: UUID, plan_id: UUID, request: Request):
    with access(request, pool_id, capability="execution-read", allow_user=True) as ctx:
        return store.read_plan(input_reader(ctx, "plan", plan_id), plan_id)


@router.post("/verification-plans/{plan_id}/decision", response_model=s.VerificationPlanView)
def decide_plan(pool_id: UUID, plan_id: UUID, payload: s.DecisionRequest, request: Request):
    with access(request, pool_id, minimum="REVIEWER") as ctx:
        return ctx.mutate(payload, lambda: store.decide_plan(ctx, plan_id, payload),
                          on_replay=lambda saved: _authorize_plan_replay(ctx, saved))
