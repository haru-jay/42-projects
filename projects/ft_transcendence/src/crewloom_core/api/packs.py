"""Shared web and MCP context-pack contract."""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from crewloom_core.api.access import access
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import packs
from crewloom_core.db.execution_access import input_reader


router = APIRouter(prefix="/internal/v1/pools/{pool_id}/context-packs")


def _replay(ctx, saved, parent_id=None):
    if parent_id is not None:
        packs.read_pack(ctx, parent_id)
    return packs.read_pack(ctx, UUID(saved["pack_id"]))


@router.post("/compile", status_code=201, response_model=s.ContextPackResponse)
def compile_pack(pool_id: UUID, payload: s.ContextPackCompileRequest, request: Request):
    with access(request, pool_id, minimum="DEVELOPER") as ctx:
        return ctx.mutate(payload, lambda: packs.compile_pack(ctx, payload), status=201,
                          on_replay=lambda saved: _replay(ctx, saved))


@router.get("/restore", response_model=s.ContextPackResponse)
def restore_pack(pool_id: UUID, query: Annotated[s.ContextPackRestoreQuery, Query()], request: Request):
    with access(request, pool_id, minimum="GUEST") as ctx:
        return packs.restore_pack(ctx, query)


@router.post("/confirm-transition", response_model=s.ContextPackResponse)
def confirm_transition(pool_id: UUID, payload: s.ContextPackTransitionRequest, request: Request):
    with access(request, pool_id, minimum="DEVELOPER") as ctx:
        return ctx.mutate(payload, lambda: packs.confirm_transition(ctx, payload),
                          on_replay=lambda saved: _replay(ctx, saved, payload.expected_pack_id))


@router.get("/{pack_id}", response_model=s.ContextPackResponse)
def get_pack(pool_id: UUID, pack_id: UUID, request: Request):
    with access(request, pool_id, capability="execution-read", allow_user=True) as ctx:
        return packs.read_pack(input_reader(ctx, "pack", pack_id), pack_id)


@router.get("/{pack_id}/status", response_model=s.ContextStatusView)
def pack_status(pool_id: UUID, pack_id: UUID, request: Request):
    with access(request, pool_id, minimum="GUEST") as ctx:
        return packs.pack_status(ctx, pack_id)


@router.post("/{pack_id}/refresh", status_code=201, response_model=s.ContextPackResponse)
def refresh_pack(pool_id: UUID, pack_id: UUID, payload: s.ContextPackRefreshRequest, request: Request):
    with access(request, pool_id, minimum="DEVELOPER") as ctx:
        return ctx.mutate(payload, lambda: packs.refresh_pack(ctx, pack_id, payload.session_id), status=201,
                          on_replay=lambda saved: _replay(ctx, saved, pack_id))
