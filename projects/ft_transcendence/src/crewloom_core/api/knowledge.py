"""Internal delegated knowledge, proposal, and import API."""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from crewloom_core.api.access import access
from crewloom_core.api.model_output import ModelOutputRoute
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import knowledge as k


router = APIRouter(prefix="/internal/v1/pools/{pool_id}", route_class=ModelOutputRoute)


@router.post("/nodes", response_model=s.KnowledgeNodeView, status_code=201)
def create_node(pool_id: UUID, payload: s.NodeCreateRequest, request: Request):
    with access(request, pool_id, "DEVELOPER") as ctx:
        return ctx.mutate(payload, lambda: k.create_node(ctx, payload), status=201,
                          on_replay=lambda saved: k.replay_node(ctx, saved))


@router.get("/nodes", response_model=s.NodeListResponse)
def nodes(pool_id: UUID, request: Request, query: Annotated[s.NodeSearchQuery, Query()]):
    with access(request, pool_id) as ctx:
        return k.list_nodes(ctx, query)


@router.get("/nodes/{node_id}", response_model=s.KnowledgeNodeView)
def node(pool_id: UUID, node_id: s.Identifier, request: Request,
         revision: Annotated[int | None, Query(ge=1)] = None):
    with access(request, pool_id) as ctx:
        return k.read_node(ctx, node_id, revision)


@router.get("/nodes/{node_id}/revisions", response_model=s.RevisionListResponse)
def revisions(pool_id: UUID, node_id: s.Identifier, request: Request, query: Annotated[s.ListQuery, Query()]):
    with access(request, pool_id) as ctx:
        return k.list_revisions(ctx, node_id, query)


@router.post("/nodes/{node_id}/archive", response_model=s.KnowledgeNodeView)
def archive(pool_id: UUID, node_id: s.Identifier, payload: s.NodeArchiveRequest, request: Request):
    with access(request, pool_id, "REVIEWER") as ctx:
        return ctx.mutate(payload, lambda: k.archive_node(ctx, node_id, payload),
                          on_replay=lambda saved: k.replay_node(ctx, saved, include_archived=True))


@router.patch("/nodes/{node_id}/access", response_model=s.KnowledgeNodeView)
def set_access(pool_id: UUID, node_id: s.Identifier, payload: s.NodeAccessUpdateRequest, request: Request):
    with access(request, pool_id, "ADMIN") as ctx:
        return ctx.mutate(payload, lambda: k.update_access(ctx, node_id, payload),
                          on_replay=lambda saved: k.replay_node(ctx, saved, include_archived=True))


@router.post("/proposals", response_model=s.ProposalResponse, status_code=201)
def propose(pool_id: UUID, payload: s.ChangeProposalRequest, request: Request):
    with access(request, pool_id, "DEVELOPER") as ctx:
        return ctx.mutate(payload, lambda: k.propose(ctx, payload), status=201,
                          on_replay=lambda saved: k.replay_proposal(ctx, saved))


@router.get("/proposals", response_model=s.ProposalListResponse)
def proposals(pool_id: UUID, request: Request, query: Annotated[s.ListQuery, Query()]):
    with access(request, pool_id) as ctx:
        return k.list_proposals(ctx, query)


@router.get("/proposals/{proposal_id}", response_model=s.ProposalResponse)
def proposal(pool_id: UUID, proposal_id: UUID, request: Request):
    with access(request, pool_id) as ctx:
        return k.read_proposal(ctx, proposal_id)


@router.post("/proposals/{proposal_id}/decision", response_model=s.ProposalResponse)
def decision(pool_id: UUID, proposal_id: UUID, payload: s.ProposalDecisionRequest, request: Request):
    def apply(ctx):
        return ctx.mutate(payload, lambda: k.decide(ctx, proposal_id, payload),
                          on_replay=lambda saved: k.replay_proposal(ctx, saved))

    with access(request, pool_id, "REVIEWER") as ctx:
        source_pool = k.proposal_source_pool(ctx, proposal_id)
        if source_pool is None:
            return apply(ctx)
    # For a shared source, acquire both pool locks in UUID order and recheck
    # the immutable source identity and live ACLs inside the deciding transaction.
    with access(request, pool_id, "REVIEWER", other_pool_id=source_pool) as ctx:
        return apply(ctx)


@router.post("/imports", response_model=s.ImportView, status_code=202)
def start_import(pool_id: UUID, payload: s.ImportRequest, request: Request):
    source_pool = k.shared_reference(payload)[0] if payload.source_kind == "ORG_SHARED" else None
    with access(request, pool_id, "DEVELOPER", other_pool_id=source_pool, delegated_caller="service-api") as ctx:
        def replay(saved):
            k.read_import(ctx, saved["import_id"])
            return saved

        return ctx.mutate(payload, lambda: k.create_import(ctx, payload), status=202, on_replay=replay)


@router.get("/imports/{import_id}", response_model=s.ImportView)
def imported(pool_id: UUID, import_id: UUID, request: Request):
    with access(request, pool_id, delegated_caller="service-api") as ctx:
        return k.read_import(ctx, import_id)
