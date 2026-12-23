"""Branch reservations and repository-adapter recovery attestations."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from crewloom_core.api.access import access, service_access
from crewloom_core.api.model_output import ModelOutputRoute
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import merges as store

router = APIRouter(prefix="/internal/v1/pools/{pool_id}", route_class=ModelOutputRoute)


@router.post("/merge-operations/prepare", response_model=s.MergeOperationView, status_code=201)
def prepare(pool_id: UUID, payload: s.MergePrepareRequest, request: Request):
    with access(request, pool_id, minimum="REVIEWER", delegated_caller="service-api") as ctx:

        def replay(saved):
            store.recheck_operation(ctx, saved["operation_id"])

        return ctx.mutate(payload, lambda: store.prepare(ctx, payload), status=201, on_replay=replay)


@router.get("/merge-operations", response_model=s.MergeOperationListResponse)
def operations(pool_id: UUID, query: Annotated[s.ListQuery, Query()], request: Request):
    with service_access(request, pool_id, capability="integration-read", allow_user=True, inactive_access="drain") as ctx:
        return store.list_items(ctx, query)


@router.get("/merge-operations/{operation_id}", response_model=s.MergeOperationView)
def operation(pool_id: UUID, operation_id: UUID, request: Request):
    with service_access(request, pool_id, capability="integration-read", allow_user=True, inactive_access="drain") as ctx:
        return store.read_operation(ctx, operation_id)


@router.post("/merge-operations/{operation_id}/start", response_model=s.MergeOperationView)
def start(pool_id: UUID, operation_id: UUID, request: Request):
    with service_access(request, pool_id, capability="integration-write", allow_user=False) as ctx:
        op = store.operation(ctx, operation_id)
        return ctx.mutate({}, lambda: store.start(ctx, op))


@router.post("/merge-operations/{operation_id}/cancel", response_model=s.MergeOperationView)
def cancel(pool_id: UUID, operation_id: UUID, payload: s.MergeCancelRequest, request: Request):
    with service_access(request, pool_id, capability="integration-write", inactive_access="drain") as ctx:
        op = store.operation(ctx, operation_id)
        return ctx.mutate(payload, lambda: store.cancel(ctx, op, payload.reason))


@router.post("/merge-operations/{operation_id}/finalize", response_model=s.MergeOperationView)
def finalize(pool_id: UUID, operation_id: UUID, payload: s.MergeFinalizeRequest, request: Request):
    with service_access(request, pool_id, capability="integration-write", inactive_access="drain") as ctx:
        op = store.operation(ctx, operation_id)
        return ctx.mutate(payload, lambda: store.finalize(ctx, op, payload))


@router.post("/merge-operations/{operation_id}/recoveries", response_model=s.RecoveryView, status_code=201)
def request_recovery(pool_id: UUID, operation_id: UUID, payload: s.RecoveryRequest, request: Request):
    with access(request, pool_id, minimum="ADMIN", inactive_access="drain" if payload.action in ("CANCEL", "RECONCILE") else None) as ctx:
        op = store.operation(ctx, operation_id)
        return ctx.mutate(payload, lambda: store.request_recovery(ctx, op, payload), status=201)


@router.get("/recoveries", response_model=s.RecoveryListResponse)
def recoveries(pool_id: UUID, query: Annotated[s.ListQuery, Query()], request: Request):
    with service_access(request, pool_id, capability="integration-read", allow_user=True, inactive_access="drain") as ctx:
        return store.list_items(ctx, query, recoveries=True)


@router.get("/recoveries/{recovery_id}", response_model=s.RecoveryView)
def recovery(pool_id: UUID, recovery_id: UUID, request: Request):
    with service_access(request, pool_id, capability="integration-read", allow_user=True, inactive_access="drain") as ctx:
        return store.read_recovery(ctx, recovery_id)


@router.post("/recoveries/{recovery_id}/evidence", response_model=s.RecoveryView)
def evidence(pool_id: UUID, recovery_id: UUID, payload: s.RecoveryEvidenceRequest, request: Request):
    with service_access(request, pool_id, capability="recovery-evidence", inactive_access="drain") as ctx:
        item, op = store.recovery(ctx, recovery_id)
        return ctx.mutate(payload, lambda: store.record_evidence(ctx, item, op, payload))
