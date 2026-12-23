"""Look up committed request metadata under the original operation's current authority."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request
from psycopg.rows import dict_row

from crewloom_core.api.access import (
    SESSION_WRITES, DomainError, access, authenticate, missing, require_activity_session, role_allows,
)
from crewloom_core.api.model_output import ModelOutputRoute
from crewloom_core.api.repositories import _repository
from crewloom_core.config import Settings
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import activity, analysis, artifacts, knowledge, merges, packs, reviews, runs, tasks, verification
from crewloom_core.worker import jobs

router = APIRouter(prefix="/internal/v1/pools/{pool_id}", route_class=ModelOutputRoute)


def _node(ctx, scope, *, archived=False):
    knowledge.read_node(ctx, scope["node_id"], scope["revision"], include_archived=archived)


def _activity(ctx, scope):
    require_activity_session(ctx.settings, ctx.pool_id, scope["session_id"])
    activity.confirmed_session(ctx, scope["session_id"])


def _node_archived(ctx, scope):
    _node(ctx, scope, archived=True)


def _requirements(ctx, scope):
    if scope["state"] == "APPROVED" and not role_allows(ctx.role, "REVIEWER"):
        raise missing()
    tasks.authorize_requirements_replay(ctx, scope)


def _assignment(ctx, resource):
    assigned = runs.assignment(ctx, resource)
    runs.require_assignable_controller(ctx, resource, assigned.runner_principal)


def _finalized(ctx, resource):
    op = merges.operation(ctx, resource)
    if op["writer_principal"] != ctx.service_identity:
        raise missing()


def _transition(ctx, resource):
    candidate = packs.read_pack(ctx, resource)
    packs.read_pack(ctx, candidate.supersedes_pack_id)


def _controller(ctx, resource):
    return runs.assignment(ctx, resource, controller=True)


def _layout(ctx, scope):
    from crewloom_core.db.views import authorize_layout_nodes
    authorize_layout_nodes(ctx, scope["node_ids"])


def _comment(ctx, review_id, comment_id):
    if all(str(item.comment_id) != comment_id for item in reviews.read_review(ctx, review_id).comments):
        raise missing()


def _refresh(ctx, parent_id, pack_id):
    packs.read_pack(ctx, parent_id)
    packs.read_pack(ctx, pack_id)


@dataclass(frozen=True)
class Operation:
    check: Callable | None
    minimum: str = "GUEST"
    capability: str | None = None
    delegated: bool = True
    # Most checks use the result. Child writes also need their parent from the original path.
    parent: bool = False
    child: bool = False
    service: str | None = None
    saved_scope: bool = False
    delegated_caller: str | None = None
    inactive_access: str | None = None


OPERATIONS = {
    ("POST", "/events/agent-activity"): Operation(_activity, service="session-manager", delegated=False, saved_scope=True),
    ("POST", "/deletions"): Operation(None, "ADMIN", inactive_access="deletion"),
    ("POST", "/deletions/{id}/retry"): Operation(None, "ADMIN", inactive_access="deletion"),
    ("POST", "/deletions/{id}/evidence"): Operation(None, capability="deletion-coordinator", delegated=False,
                                                     inactive_access="deletion"),
    ("PUT", "/rag/configuration"): Operation(None, "ADMIN"),
    ("POST", "/index-jobs"): Operation(jobs.authorize, "DEVELOPER"),
    ("POST", "/index-jobs/{id}/decision"): Operation(jobs.authorize, "REVIEWER"),
    ("POST", "/drift-analyses"): Operation(analysis.read_drift, delegated_caller="service-api"),
    ("POST", "/reviews/{id}/explanations"): Operation(jobs.authorize, "DEVELOPER"),
    ("POST", "/operator-jobs/{id}/retry"): Operation(jobs.authorize_retry, "ADMIN"),
    ("PATCH", "/views/userflow-canvas/layout"): Operation(_layout, "DEVELOPER", saved_scope=True),
    ("POST", "/actors/sync"): Operation(None, service="membership-sync"),
    ("PUT", "/policy"): Operation(None, "ADMIN"),
    ("POST", "/test-suites"): Operation(verification.read_suite, "DEVELOPER"),
    ("POST", "/test-suites/{id}/decision"): Operation(verification.read_suite, "REVIEWER"),
    ("POST", "/verification-plans"): Operation(verification.read_plan, "DEVELOPER"),
    ("POST", "/verification-plans/{id}/decision"): Operation(verification.read_plan, "REVIEWER"),
    ("POST", "/verification-runs"): Operation(runs.read_run, delegated_caller="service-api", inactive_access="drain"),
    ("POST", "/verification-runs/{id}/bind-candidate"): Operation(
        runs.read_run, capability="candidate-bind", delegated=False
    ),
    ("POST", "/verification-runs/{id}/runner-assignment"): Operation(
        _assignment, capability="run-coordinate", delegated=False
    ),
    ("POST", "/verification-runs/{id}/start"): Operation(
        _controller, capability="runner-control", delegated=False
    ),
    ("PUT", "/verification-runs/{id}/result"): Operation(
        _controller, capability="runner-control", delegated=False
    ),
    ("POST", "/verification-runs/{id}/cancel"): Operation(runs.authorize_cancel, capability="run-coordinate"),
    ("POST", "/verification-runs/{id}/manual-evidence"): Operation(runs.read_run, "REVIEWER", parent=True),
    ("POST", "/reviews"): Operation(reviews.authorize_replay, "DEVELOPER", saved_scope=True, delegated_caller="service-api"),
    ("POST", "/reviews/{id}/decision"): Operation(reviews.authorize_replay, "REVIEWER", saved_scope=True),
    ("POST", "/reviews/{id}/comments"): Operation(_comment, "DEVELOPER", child=True),
    ("POST", "/merge-operations/prepare"): Operation(merges.operation, "REVIEWER"),
    ("POST", "/merge-operations/{id}/start"): Operation(
        merges.operation, capability="integration-write", delegated=False
    ),
    ("POST", "/merge-operations/{id}/cancel"): Operation(
        merges.operation, capability="integration-write", delegated=False
    ),
    ("POST", "/merge-operations/{id}/finalize"): Operation(
        _finalized, capability="integration-write", delegated=False
    ),
    ("POST", "/merge-operations/{id}/recoveries"): Operation(merges.recovery, "ADMIN"),
    ("POST", "/recoveries/{id}/evidence"): Operation(
        merges.recovery, capability="recovery-evidence", delegated=False
    ),
    ("POST", "/tasks"): Operation(tasks.authorize_task_replay, "DEVELOPER", saved_scope=True),
    ("POST", "/tasks/{id}/lifecycle"): Operation(tasks.authorize_task_replay, "DEVELOPER", saved_scope=True),
    ("PUT", "/tasks/{id}/requirements"): Operation(_requirements, "DEVELOPER", saved_scope=True),
    ("POST", "/tasks/{id}/planning-changes"): Operation(tasks.planning_change, "DEVELOPER"),
    ("POST", "/planning-changes/{id}/decision"): Operation(tasks.planning_change, "REVIEWER"),
    ("POST", "/task-proposals"): Operation(tasks.creation_proposal, "DEVELOPER"),
    ("POST", "/task-proposals/{id}/decision"): Operation(tasks.creation_proposal, "REVIEWER"),
    ("POST", "/milestones"): Operation(tasks.authorize_milestone_replay, "DEVELOPER", saved_scope=True),
    ("PUT", "/milestones/{id}"): Operation(tasks.authorize_milestone_replay, "DEVELOPER", saved_scope=True),
    ("POST", "/artifacts"): Operation(artifacts.source, service="worker"),
    ("POST", "/redaction-scans"): Operation(artifacts.read_report, service="worker"),
    ("POST", "/proposals/{id}/decision"): Operation(knowledge.read_proposal, "REVIEWER"),
    ("POST", "/context-packs/confirm-transition"): Operation(_transition, "DEVELOPER"),
    ("PATCH", "/repositories/{id}/access"): Operation(_repository, "ADMIN"),
    ("POST", "/imports"): Operation(knowledge.read_import, "DEVELOPER"),
    ("POST", "/proposals"): Operation(knowledge.read_proposal, "DEVELOPER"),
    ("POST", "/nodes"): Operation(_node, "DEVELOPER", saved_scope=True),
    ("POST", "/nodes/{id}/archive"): Operation(_node_archived, "REVIEWER", saved_scope=True),
    ("PATCH", "/nodes/{id}/access"): Operation(_node_archived, "ADMIN", saved_scope=True),
    ("POST", "/context-packs/compile"): Operation(packs.read_pack, "DEVELOPER"),
    ("POST", "/context-packs/{id}/refresh"): Operation(_refresh, "DEVELOPER", child=True),
    ("POST", "/repositories"): Operation(_repository, "ADMIN"),
    ("POST", "/repositories/{id}/probe-result"): Operation(
        _repository, service="repository-adapter", delegated=False
    ),
}


@router.get("/idempotency-records/{idempotency_key:path}", response_model=s.IdempotencyRecordView)
def lookup(
    pool_id: UUID,
    idempotency_key: s.Identifier,
    query: Annotated[s.IdempotencyLookupQuery, Query()],
    request: Request,
):
    authenticate(request, Settings())
    prefix = "/internal/v1/pools/"
    if not query.canonical_path.startswith(prefix):
        raise missing()
    pool_segment, _, tail = query.canonical_path[len(prefix):].partition("/")
    creation = query.method == "POST" and tail in ("verification-runs", "drift-analyses")
    if pool_segment != str(pool_id):
        try:
            if not creation or UUID(pool_segment) != pool_id:
                raise missing()
        except ValueError:
            raise missing() from None
    parts = tail.split("/")
    identifier = None
    if (len(parts) == 3 and parts[0] != "views") or (len(parts) == 2 and parts[0] == "milestones"):
        identifier = parts[1]
        parts[1] = "{id}"
    template = "/" + "/".join(parts)
    op = OPERATIONS.get((query.method, template))
    if not op:
        raise missing()
    try:
        with access(
            request,
            pool_id,
            op.minimum,
            capability=op.capability,
            allow_user=op.delegated,
            service=op.service,
            repository_id=identifier,
            artifact_service=op.service == "worker",
            inactive_access=op.inactive_access,
            delegated_caller=op.delegated_caller,
        ) as ctx:
            if getattr(request.state, "model_output", False):
                session_template = template.replace(
                    "{id}", "{task_id}" if parts[0] == "tasks" else "{pack_id}"
                )
                if query.method != "POST" or session_template not in SESSION_WRITES:
                    raise missing()
            stored_path = (ctx.creation_record_path(tail, idempotency_key, query.canonical_path)
                           if creation else query.canonical_path)
            with ctx.db.cursor(row_factory=dict_row) as cur:
                record = cur.execute(
                    """
                    SELECT lookup_scope,idempotency_key,method,canonical_path,status,result_resource_id,completed_at,
                           full_response_expires_at,minimal_record_expires_at,
                           (status <> 'IN_PROGRESS' AND response_body IS NOT NULL) AS full_response_available
                    FROM core.idempotency_records
                    WHERE scope_key=%s AND principal=%s AND method=%s AND canonical_path=%s AND idempotency_key=%s
                      AND (minimal_record_expires_at IS NULL OR minimal_record_expires_at > statement_timestamp())
                """,
                    (str(pool_id), ctx.principal, query.method, stored_path, idempotency_key),
                ).fetchone()
            if not record:
                raise missing()
            if creation:
                record["canonical_path"] = f"{prefix}{pool_id}/{tail}"
            scope = record.pop("lookup_scope")
            if op.check is None:
                return record
            if not record["result_resource_id"] and not (op.saved_scope and record["status"] == "FAILED"):
                raise missing()
            resource = record["result_resource_id"]
            if parts[0] == "verification-runs" and identifier:
                ctx.require_resource(identifier)
            if op.saved_scope:
                if not scope:
                    raise missing()
                op.check(ctx, scope)
            elif op.child:
                op.check(ctx, identifier, resource)
            else:
                op.check(ctx, identifier if op.parent else resource)
            return record
    except DomainError as exc:
        if exc.status in (403, 404, 409):
            raise missing() from None
        raise
