"""Delegated GraphRAG configuration, evidence queries and reindex decisions."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from crewloom_core.api.access import access
from crewloom_core.api.model_output import ModelOutputRoute
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import rag


router = APIRouter(prefix="/internal/v1/pools/{pool_id}", route_class=ModelOutputRoute)


class IndexStatusView(s.ContractModel):
    """Current-head coverage for the caller's readable, active nodes."""

    model_config_revision: int
    embedding_model: str
    embedding_dimensions: int
    redaction_rule_version: str
    indexed_nodes: int
    stale_nodes: int
    missing_nodes: int
    oldest_unindexed_revision_at: datetime | None
    index_lagging: bool


@router.get("/rag/index-status", response_model=IndexStatusView)
def index_status(pool_id: UUID, request: Request):
    with access(request, pool_id) as ctx:
        return rag.index_status(ctx)


@router.get("/rag/configuration", response_model=s.RagConfigurationView)
def configuration(pool_id: UUID, request: Request):
    with access(request, pool_id) as ctx:
        return rag.get_configuration(ctx)


@router.put("/rag/configuration", response_model=s.RagConfigurationView)
def configure(pool_id: UUID, payload: s.RagConfigurationRequest, request: Request):
    with access(request, pool_id, "ADMIN") as ctx:
        # Omitting the flag and explicitly disabling it share the pre-upgrade idempotency hash.
        return ctx.mutate(
            payload.model_dump(mode="json", exclude_defaults=True),
            lambda: rag.configure(ctx, payload),
            on_replay=s.RagConfigurationView.model_validate,
        )


@router.post("/rag/query", response_model=s.RagAnswer)
def query(pool_id: UUID, payload: s.RagQueryRequest, request: Request):
    with access(request, pool_id, snapshot_read=True) as ctx:
        return rag.query(ctx, payload)


@router.post("/index-jobs", response_model=s.IndexJobView, status_code=202)
def create_index(pool_id: UUID, payload: s.IndexJobRequest, request: Request):
    with access(request, pool_id, "DEVELOPER") as ctx:
        return ctx.mutate(
            payload,
            lambda: rag.create_index(ctx, payload),
            status=202,
            on_replay=lambda saved: rag.read_index(ctx, saved["job_id"]),
        )


@router.get("/index-jobs", response_model=s.IndexJobListResponse)
def list_indexes(pool_id: UUID, request: Request, query: Annotated[s.ListQuery, Query()]):
    with access(request, pool_id) as ctx:
        return rag.list_indexes(ctx, query)


@router.get("/index-jobs/{job_id}", response_model=s.IndexJobView)
def index(pool_id: UUID, job_id: UUID, request: Request):
    with access(request, pool_id) as ctx:
        return rag.read_index(ctx, job_id)


@router.post("/index-jobs/{job_id}/decision", response_model=s.IndexJobView)
def decide_index(pool_id: UUID, job_id: UUID, payload: s.DecisionRequest, request: Request):
    with access(request, pool_id, "REVIEWER") as ctx:
        return ctx.mutate(
            payload,
            lambda: rag.decide_index(ctx, job_id, payload),
            on_replay=lambda saved: rag.read_index(ctx, job_id),
        )
