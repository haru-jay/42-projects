"""Repository metadata and scoped adapter attestations. Core never resolves a credential."""

import re
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from crewloom_core.api.access import DomainError, access, missing
from crewloom_core.api.model_output import ModelOutputRoute
from crewloom_core.db.execution_access import input_reader
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.redactor import KNOWN, USERINFO, UNSAFE


router = APIRouter(prefix="/internal/v1/pools/{pool_id}", route_class=ModelOutputRoute)
_PUBLIC_FIELDS = "repository_id, connector_id, default_branch, state, capabilities, last_error"
_SIGNED_REFERENCE = re.compile(
    r"(?:^|[?&#])(?:access_token|token|password|signature|x-amz-signature)="
    r"|(?:^|[/=:])glpat-[A-Za-z0-9_-]{12,}", re.IGNORECASE)


def _check_reference(reference):
    if (any(c.isspace() or ord(c) < 32 for c in reference)
            or any(rule.search(reference) for rule in (KNOWN, USERINFO, UNSAFE, _SIGNED_REFERENCE))):
        raise DomainError(422, s.ErrorCode.VALIDATION_ERROR, "Provide an opaque repository or credential reference")


def _repository(ctx, repository_id):
    with ctx.db.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute(f"""
            SELECT {_PUBLIC_FIELDS} FROM core.repositories WHERE pool_id=%s AND repository_id=%s
        """, (ctx.pool_id, repository_id)).fetchone()
    if row is None:
        raise missing()
    return s.RepositoryView.model_validate(row)


@router.post("/repositories", response_model=s.RepositoryView, status_code=201)
def register(pool_id: UUID, payload: s.RepositoryRegisterRequest, request: Request):
    with access(request, pool_id, minimum="ADMIN") as ctx:
        def create():
            _check_reference(payload.remote_reference)
            _check_reference(payload.credential_reference)
            inserted = ctx.db.execute("""
                INSERT INTO core.repositories (pool_id, repository_id, connector_id, remote_reference,
                    credential_reference, default_branch, capabilities, initial_probe_requires_head)
                VALUES (%s,%s,%s,%s,%s,%s,'[]',%s) ON CONFLICT (repository_id) DO NOTHING
            """, (pool_id, payload.repository_id, payload.connector_id, payload.remote_reference,
                  payload.credential_reference, payload.default_branch, payload.initial_probe_requires_head))
            current = _repository(ctx, payload.repository_id)
            if not inserted.rowcount:
                raise DomainError(409, s.ErrorCode.REVISION_CONFLICT, "Repository is already registered")
            return current

        return ctx.mutate(payload, create, status=201)


@router.get("/repositories", response_model=s.RepositoryListResponse)
def repositories(pool_id: UUID, query: Annotated[s.ListQuery, Query()], request: Request):
    with access(request, pool_id) as ctx:
        with ctx.db.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(f"""
                SELECT {_PUBLIC_FIELDS} FROM core.repositories
                WHERE pool_id=%s AND (%s::text IS NULL OR state=%s) ORDER BY repository_id
            """, (pool_id, query.status, query.status)).fetchall()
        return ctx.page([s.RepositoryView.model_validate(row) for row in rows], query,
                        key=lambda item: item.repository_id)


@router.get("/repositories/{repository_id}", response_model=s.RepositoryView)
def repository(pool_id: UUID, repository_id: s.Identifier, request: Request):
    with access(request, pool_id) as ctx:
        return _repository(ctx, repository_id)


@router.get("/repositories/{repository_id}/connection", response_model=s.RepositoryConnectionView)
def connection(pool_id: UUID, repository_id: s.Identifier, request: Request):
    with access(request, pool_id, service=("repository-adapter", "worker"), repository_id=repository_id,
                capability="execution-read") as ctx:
        input_reader(ctx, "repository", repository_id)
        with ctx.db.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute("""
                SELECT repository_id, connector_id, remote_reference, credential_reference, object_format, state
                FROM core.repositories WHERE pool_id=%s AND repository_id=%s
            """, (pool_id, repository_id)).fetchone()
        if row is None:
            raise missing()
        return s.RepositoryConnectionView.model_validate(row)


@router.patch("/repositories/{repository_id}/access", response_model=s.RepositoryView)
def update_access(pool_id: UUID, repository_id: s.Identifier, payload: s.RepositoryAccessUpdateRequest, request: Request):
    with access(request, pool_id, minimum="ADMIN") as ctx:
        def update():
            _check_reference(payload.credential_reference)
            row = ctx.db.execute("""
                SELECT credential_reference, state FROM core.repositories WHERE pool_id=%s AND repository_id=%s
            """, (pool_id, repository_id)).fetchone()
            if row is None:
                raise missing()
            credential, state = row
            if state == "ARCHIVED":
                raise DomainError(409, s.ErrorCode.REVISION_CONFLICT, "Repository is archived")
            if credential != payload.credential_reference:
                ctx.db.execute("""
                    UPDATE core.repositories SET credential_reference=%s, state='CONNECTING',
                        capabilities='[]', last_error=NULL WHERE pool_id=%s AND repository_id=%s
                """, (payload.credential_reference, pool_id, repository_id))
            return _repository(ctx, repository_id)

        return ctx.mutate(payload, update)


@router.post("/repositories/{repository_id}/probe-result", response_model=s.RepositoryView)
def probe(pool_id: UUID, repository_id: s.Identifier, payload: s.RepositoryProbeResult, request: Request):
    with access(request, pool_id, service="repository-adapter", repository_id=repository_id) as ctx:
        row = ctx.db.execute("""
            SELECT initial_probe_requires_head, initial_expected_head_sha, state FROM core.repositories
            WHERE pool_id=%s AND repository_id=%s
        """, (pool_id, repository_id)).fetchone()
        if row is None:
            raise missing()
        required, pinned, state = row
        expected, observed = payload.expected_initial_head_sha, payload.observed_head_sha
        ready = payload.state == "READY"
        mismatch = required and (
            (pinned is not None and expected is not None and pinned != expected)
            or (ready and (expected is None or observed != expected))
            or (observed is not None and (expected or pinned) is not None and observed != (expected or pinned))
        )

        def record():
            if state == "ARCHIVED":
                raise DomainError(409, s.ErrorCode.REVISION_CONFLICT, "Repository is archived")
            if mismatch:
                # Keep the first supplied expectation even when the initial observation disagrees.
                ctx.db.execute("""
                    UPDATE core.repositories SET initial_expected_head_sha=COALESCE(initial_expected_head_sha,%s),
                        last_observed_head_sha=%s, last_error='Initial HEAD does not match'
                    WHERE pool_id=%s AND repository_id=%s
                """, (expected, observed, pool_id, repository_id))
                return s.ErrorResponse(error_code=s.ErrorCode.PROBE_HEAD_MISMATCH,
                                       message="Initial repository HEAD does not match the expected commit")
            ctx.db.execute("""
                UPDATE core.repositories SET state=%s, capabilities=%s, last_error=%s, last_observed_head_sha=%s,
                    object_format=CASE WHEN %s THEN %s ELSE object_format END,
                    initial_expected_head_sha=CASE WHEN initial_probe_requires_head
                        THEN COALESCE(initial_expected_head_sha,%s) ELSE initial_expected_head_sha END,
                    initial_probe_requires_head=initial_probe_requires_head AND NOT %s
                WHERE pool_id=%s AND repository_id=%s
            """, (payload.state, Jsonb(payload.capabilities if ready else []),
                  None if ready else "Repository probe failed", observed, ready, payload.object_format,
                  expected, ready, pool_id, repository_id))
            return _repository(ctx, repository_id)

        return ctx.mutate(payload, record, status=409 if mismatch else 200)
