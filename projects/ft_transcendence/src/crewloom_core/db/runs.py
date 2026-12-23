"""Candidate-bound verification runs and immutable evidence."""

from datetime import UTC, datetime
from fnmatch import fnmatchcase
from typing import Literal
from uuid import uuid4

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import Field, StrictBool, ValidationError

from crewloom_core import artifact_service
from crewloom_core.api.access import DomainError, forbidden, missing, require_service_pool, role_allows
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import artifacts, packs, run_evidence, verification
from crewloom_core.db.knowledge import conflict
from crewloom_core.db.reservations import require_task_unreserved
from crewloom_core.db.tasks import _event


class CandidateClassificationEvidence(s.ContractModel):
    """Digest-verified JSON identified by the repository adapter's classification_evidence_id."""

    source_commit_sha: s.GitOid
    expected_target_head_sha: s.GitOid
    candidate_commit_sha: s.GitOid
    changed_paths: list[str]
    classification: Literal["CODE", "DOCUMENTATION"]
    source_author_user_ids: list[s.Identifier] = Field(min_length=1)
    unsafe_file_modes: StrictBool | None = None
    execution_affecting_content: StrictBool | None = None
    impact_evidence_hash: s.Hash256 | None = None
    # Covers the source and target change sets identified by impact_evidence_hash.
    project_wide_build_config_dependency_files_changed: StrictBool | None = None


def _changed(ctx, run):
    _event(ctx, run.request.task_node_id, kind="VERIFICATION_CHANGED", resource_id=run.run_id)
    return run


def _json(value):
    return Jsonb(value.model_dump(mode="json"))


def _row(ctx, run_id):
    with ctx.db.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute(
            "SELECT * FROM core.verification_runs WHERE pool_id=%s AND run_id=%s", (ctx.pool_id, run_id)
        ).fetchone()
    if not row:
        raise missing()
    if ctx.service_identity:
        ctx.require_repository(row["repository_id"])
    reader = (
        ctx.as_user(
            row["requested_by"], minimum="DEVELOPER", expected_revision=row["requested_membership_revision"]
        )
        if ctx.service_identity
        else ctx
    )
    packs.task_requirements(reader, row["task_node_id"])
    packs._visible_items(reader, row["pack_id"])
    verification.read_plan(reader, row["plan_id"])
    return row


def _view(row):
    req = s.VerificationRunRequest.model_validate(row["request"])
    return s.VerificationRunView(
        run_id=row["run_id"],
        request=req,
        requested_by=row["requested_by"],
        binding_manifest_hash=row["binding_manifest_hash"],
        plan_hash=row["plan_hash"],
        status=row["state"],
        failure_reason=row["failure_reason"],
        source_commit_sha=req.source_commit_sha,
        expected_target_head_sha=req.expected_target_head_sha,
        candidate_commit_sha=row["candidate_commit_sha"],
        candidate_artifact_id=(row["binding"] or {}).get("candidate_artifact_id"),
        change_scope_hash=row["change_scope_hash"],
        evidence_scope_hashes=row["scope_hashes"],
        reuse_assessment=row["assessment"],
    )


def read_run(ctx, run_id):
    return _view(_row(ctx, run_id))


def read_results(ctx, run_id):
    run = read_run(ctx, run_id)
    plan = verification.read_plan(ctx, run.request.plan_id)
    return run_evidence.collect(ctx, run_id).view(ctx, run, plan)


def read_content(ctx, run_id, artifact_id, check_id):
    _row(ctx, run_id)
    return run_evidence.collect(ctx, run_id).content(ctx, artifact_id, check_id)


def source_authors(ctx, run_id):
    return _row(ctx, run_id)["source_authors"] or []


def read_review_target(ctx, run_id):
    row = _row(ctx, run_id)
    if not row["source_authors"]:
        raise missing()
    return _view(row), row["source_authors"]


def candidate_binding(ctx, run_id):
    data = _row(ctx, run_id)["binding"]
    return s.CandidateBindingRequest.model_validate(data) if data else None


def _not_ready(task, reasons):
    return DomainError(
        409,
        s.ErrorCode.PLAN_NOT_READY,
        "Verification prerequisites are incomplete",
        details={"task_node_id": task, "missing_requirements": reasons},
    )


def _plan(ctx, req):
    packs.task_requirements(ctx, req.task_node_id)
    current = ctx.db.execute(
        "SELECT plan_id FROM core.task_approved_plans WHERE pool_id=%s AND task_node_id=%s",
        (ctx.pool_id, req.task_node_id),
    ).fetchone()
    if not current or current[0] != req.plan_id:
        raise _not_ready(req.task_node_id, ["APPROVED_PLAN_REQUIRED"])
    plan = verification.read_plan(ctx, req.plan_id)
    pack = packs.read_pack(ctx, req.context_pack_id)
    reasons = []
    if pack.task_node_id != req.task_node_id:
        raise missing()
    if pack.requirements_state != "APPROVED" or "REQUIREMENTS_DRAFT" in plan.missing_requirements:
        reasons.append("APPROVED_REQUIREMENTS_REQUIRED")
    if "SUITE_NOT_APPROVED" in plan.missing_requirements:
        reasons.append("APPROVED_SUITE_REQUIRED")
    if (
        plan.state != "APPROVED"
        or plan.approved_binding_manifest_hash != pack.binding_manifest_hash
        or set(plan.missing_requirements) - {"SUITE_NOT_APPROVED", "REQUIREMENTS_DRAFT"}
    ):
        reasons.append("APPROVED_PLAN_REQUIRED")
    if reasons:
        raise _not_ready(req.task_node_id, reasons)
    return plan, pack


def ensure_current(ctx, run_id):
    row = _row(ctx, run_id)
    primary = ctx.as_user(
        row["requested_by"], minimum="DEVELOPER", expected_revision=row["requested_membership_revision"]
    )
    return _plan(primary, s.VerificationRunRequest.model_validate(row["request"]))[0]


def ensure_environment(ctx, stamp, plan):
    expected = {
        c.check_id: (
            c.suite_version_id,
            verification.read_suite(ctx, c.suite_version_id).definition.environment_digest,
        )
        for c in plan.definition.checks
        if c.evidence_kind == "AUTOMATED"
    }
    actual = {
        r.check_id: (r.test_suite_version, r.environment_digest)
        for r in getattr(stamp, "check_environment_records", [])
    }
    if expected != actual:
        raise DomainError(
            409, s.ErrorCode.ENVIRONMENT_DIGEST_MISMATCH, "Verified check environment differs from plan"
        )


def create(ctx, req):
    plan, pack = _plan(ctx, req)
    require_task_unreserved(ctx, req.task_node_id)
    repo = ctx.db.execute(
        "SELECT object_format,state,capabilities FROM core.repositories WHERE pool_id=%s AND repository_id=%s",
        (ctx.pool_id, req.repository_id),
    ).fetchone()
    if not repo:
        raise missing()
    if repo[1] != "READY" or not {"CANDIDATE_BUILD", "VERIFICATION"} <= set(repo[2]):
        raise conflict("Repository is unavailable for verification")
    if any(
        len(oid) != {"sha1": 40, "sha256": 64}.get(repo[0])
        for oid in (req.source_commit_sha, req.review_base_commit_sha, req.expected_target_head_sha)
    ):
        raise conflict("Commit format differs from repository")
    if not ctx.db.execute(
        """SELECT 1 FROM core.artifact_catalog WHERE pool_id=%s AND repository_id=%s
                          AND commit_sha=%s AND kind='SOURCE' AND redaction_state <> 'QUARANTINED'""",
        (ctx.pool_id, req.repository_id, req.source_commit_sha),
    ).fetchone():
        raise conflict("Source commit has no registered snapshot")
    if req.revalidate_review_id:
        from crewloom_core.db.reviews import revalidation_source

        old, _ = revalidation_source(ctx, req.revalidate_review_id)
        if old.request.task_node_id != req.task_node_id or old.request.repository_id != req.repository_id:
            raise missing()
    (revision,) = ctx.db.execute(
        "SELECT max(revision) FROM core.pool_policy_revisions WHERE pool_id=%s", (ctx.pool_id,)
    ).fetchone()
    scope = s.canonical_hash(
        {
            "repository_id": req.repository_id,
            "target_branch": req.target_branch,
            "task_node_id": req.task_node_id,
            "source_commit_sha": req.source_commit_sha,
            "review_base_commit_sha": req.review_base_commit_sha,
            "binding_manifest_hash": pack.binding_manifest_hash,
            "plan_hash": plan.plan_hash,
            "review_policy_revision": revision,
        }
    )
    (run_id,) = ctx.db.execute(
        """INSERT INTO core.verification_runs(pool_id,task_node_id,repository_id,requested_by,
        requested_membership_revision,pack_id,plan_id,request,binding_manifest_hash,plan_hash,change_scope_hash,state)
        SELECT %s,%s,%s,user_id,membership_revision,%s,%s,%s,%s,%s,%s,'QUEUED' FROM core.actor_snapshots
        WHERE pool_id=%s AND user_id=%s RETURNING run_id""",
        (
            ctx.pool_id,
            req.task_node_id,
            req.repository_id,
            req.context_pack_id,
            req.plan_id,
            _json(req),
            pack.binding_manifest_hash,
            plan.plan_hash,
            scope,
            ctx.pool_id,
            ctx.actor,
        ),
    ).fetchone()
    ctx.db.execute(
        "UPDATE core.tasks SET active_run_id=%s,active_change_scope_hash=%s WHERE pool_id=%s AND task_node_id=%s",
        (run_id, scope, ctx.pool_id, req.task_node_id),
    )
    return _changed(ctx, read_run(ctx, run_id))


def list_runs(ctx, query):
    ids = ctx.db.execute(
        """SELECT run_id FROM core.verification_runs WHERE pool_id=%s
        AND (%s::text IS NULL OR state=%s) AND (%s::text IS NULL OR task_node_id=%s) ORDER BY run_id""",
        (ctx.pool_id, query.status, query.status, query.task_node_id, query.task_node_id),
    ).fetchall()
    items = []
    for (run_id,) in ids:
        try:
            items.append(read_run(ctx, run_id))
        except DomainError as exc:
            if exc.status not in (403, 404):
                raise
    return ctx.page(items, query, key=lambda run: run.run_id)


def _artifact(ctx, ident, kind, run, commit):
    digest, actual, state, repo, sha = artifacts.source(ctx, ident)
    if (actual, repo, sha) != (kind, run.request.repository_id, commit) or state == "QUARANTINED":
        raise conflict("Artifact is incompatible with this candidate")
    return digest


def _attestation(ctx, run, binding):
    digest = _artifact(ctx, binding.classification_evidence_id, "EVIDENCE", run, binding.candidate_commit_sha)
    try:
        data = CandidateClassificationEvidence.model_validate_json(
            artifact_service.read_bytes(ctx, binding.classification_evidence_id, digest)
        ).model_dump()
    except ValidationError:
        raise conflict("Invalid candidate classification artifact") from None
    expected = {
        "source_commit_sha": run.source_commit_sha,
        "expected_target_head_sha": run.expected_target_head_sha,
        "candidate_commit_sha": binding.candidate_commit_sha,
        "changed_paths": binding.changed_paths,
        "classification": binding.classification,
    }
    if any(data[k] != v for k, v in expected.items()):
        raise conflict("Classification artifact differs from candidate")
    if not all(x.strip() for x in data["source_author_user_ids"]):
        raise conflict("Source author attestation required")
    if binding.impact_evidence and data.get("impact_evidence_hash") != binding.impact_evidence.evidence_hash:
        raise conflict("Impact artifact differs from candidate")
    return data


def _assessment(ctx, run, binding, passed, shared_files_changed):
    from crewloom_core.db.reviews import revalidation_source

    # At bind time the candidate authors have not yet been persisted. Only a
    # completed run can reuse approval, after checking its own author list.
    old, active = revalidation_source(
        ctx, run.request.revalidate_review_id, candidate_run_id=run.run_id if passed else None
    )
    e = binding.impact_evidence
    if not e or (
        e.previous_target_head_sha,
        e.current_target_head_sha,
        e.repository_id,
        e.target_branch,
        e.source_commit_sha,
    ) != (
        old.expected_target_head_sha,
        run.expected_target_head_sha,
        run.request.repository_id,
        run.request.target_branch,
        run.source_commit_sha,
    ):
        raise conflict("Impact analysis differs from revalidation inputs")
    (policy,) = ctx.db.execute(
        "SELECT review_reuse FROM core.pool_policy_revisions WHERE pool_id=%s ORDER BY revision DESC LIMIT 1",
        (ctx.pool_id,),
    ).fetchone()
    same = old.change_scope_hash == run.change_scope_hash
    changed = [p.lower() for p in e.changed_paths + e.target_changed_paths]
    shared_files = {
        "makefile",
        "cmakelists.txt",
        "dockerfile",
        "package.json",
        "pyproject.toml",
        "go.mod",
        "cargo.toml",
        "pom.xml",
        "build.gradle",
        "build.gradle.kts",
        "requirements.txt",
        "package-lock.json",
        "pnpm-lock.yaml",
        "go.sum",
        "tsconfig.json",
    }
    touches_shared = any(
        p.rsplit("/", 1)[-1] in shared_files
        or p.endswith(".lock")
        or p.startswith((".github/workflows/", "build/", "config/"))
        for p in changed
    )
    full = (
        e.analysis_scope == "FULL_DEPENDENCY_GRAPH"
        and not e.uncovered_paths
        and shared_files_changed is False
        and not touches_shared
    )
    disjoint = set(e.impacted_paths + e.changed_paths).isdisjoint(e.target_changed_paths)
    gates = {
        "SCOPE_CHANGED": same,
        "CONFLICT_RESOLUTION": not e.conflict_resolved,
        "INCOMPLETE_COVERAGE": full,
        "OVERLAPPING_PATHS": disjoint,
        "POLICY_REQUIRES_APPROVAL": policy == "DISJOINT_PATHS",
        "APPROVAL_INACTIVE": active,
        "TARGET_NOT_DESCENDANT": e.target_is_descendant,
        "CANDIDATE_NOT_VERIFIED": passed,
    }
    reasons = [k for k, v in gates.items() if not v]
    return old, s.ReviewReuseAssessment(
        review_id=run.request.revalidate_review_id,
        verdict="REAPPROVAL_REQUIRED" if reasons else "REUSABLE",
        source_scope_unchanged=same,
        no_conflict_resolution=not e.conflict_resolved,
        impact_coverage_complete=full,
        target_changes_disjoint=disjoint,
        evidence_artifact_id=binding.classification_evidence_id,
        reasons=reasons,
    )


def bind(ctx, run_id, binding):
    run = read_run(ctx, run_id)
    if (
        run.status != "QUEUED"
        or run.candidate_commit_sha
        or len(binding.candidate_commit_sha) != len(run.source_commit_sha)
    ):
        raise conflict("Run cannot bind this candidate")
    if bool(run.request.revalidate_review_id) != bool(binding.impact_evidence):
        raise conflict("Impact analysis is required exactly for revalidation")
    plan = ensure_current(ctx, run_id)
    _artifact(ctx, binding.candidate_artifact_id, "CANDIDATE", run, binding.candidate_commit_sha)
    data = _attestation(ctx, run, binding)
    if plan.definition.work_kind == "DOCUMENTATION":
        paths = binding.changed_paths
        if (
            binding.classification != "DOCUMENTATION"
            or not paths
            or data.get("unsafe_file_modes") is not False
            or data.get("execution_affecting_content") is not False
            or not all(
                not p.startswith("/")
                and "\\" not in p
                and not set(p.split("/")) & {"", ".", ".."}
                and p.lower().endswith((".md", ".txt", ".rst"))
                and any(fnmatchcase(p, pattern) for pattern in plan.definition.document_path_allowlist)
                for p in paths
            )
        ):
            raise conflict("Candidate requires a code verification plan")
    scopes = {
        c.check_id: run.change_scope_hash
        if c.scope == "SOURCE_CHANGE"
        else s.canonical_hash(
            {"change_scope_hash": run.change_scope_hash, "candidate_commit_sha": binding.candidate_commit_sha}
        )
        for c in plan.definition.checks
        if c.evidence_kind == "MANUAL"
    }
    shared_files_changed = data["project_wide_build_config_dependency_files_changed"]
    old, assessment = (
        _assessment(ctx, run, binding, False, shared_files_changed)
        if binding.impact_evidence
        else (None, None)
    )
    state = (
        "QUEUED"
        if any(c.evidence_kind == "AUTOMATED" for c in plan.definition.checks)
        else "WAITING_EVIDENCE"
    )
    ctx.db.execute(
        """UPDATE core.verification_runs SET candidate_commit_sha=%s,binding=%s,source_authors=%s,scope_hashes=%s,
        assessment=%s,state=%s,candidate_bound_by=%s,bound_at=now(),
        project_wide_build_config_dependency_files_changed=%s WHERE run_id=%s""",
        (
            binding.candidate_commit_sha,
            _json(binding),
            Jsonb(data["source_author_user_ids"]),
            Jsonb(scopes),
            _json(assessment) if assessment else None,
            state,
            ctx.service_identity,
            shared_files_changed,
            run_id,
        ),
    )
    if old and old.change_scope_hash == run.change_scope_hash:
        for evidence_id, check, actor, payload, at in ctx.db.execute(
            """SELECT evidence_id,check_id,actor_user_id,payload,recorded_at
                FROM core.manual_evidence e WHERE run_id=%s AND NOT EXISTS (
                    SELECT FROM core.manual_evidence next WHERE next.replaces_evidence_id=e.evidence_id
                )""",
            (old.run_id,),
        ).fetchall():
            if (
                scopes.get(check) != payload["attested_scope_hash"]
                or payload["outcome"] != "PASSED"
                or actor in data["source_author_user_ids"]
                or artifacts.source(ctx, payload["evidence_artifact_id"])[2] == "QUARANTINED"
            ):
                continue
            try:
                reviewer = ctx.as_user(actor, minimum="REVIEWER")
                _row(reviewer, run_id)
            except DomainError as exc:
                if exc.status in (403, 404):
                    continue
                raise
            ctx.db.execute(
                """INSERT INTO core.manual_evidence(run_id,check_id,actor_user_id,payload,recorded_at,reused_from_evidence_id)
                              VALUES (%s,%s,%s,%s,%s,%s)""",
                (run_id, check, actor, Jsonb(payload), at, evidence_id),
            )
        _aggregate(ctx, run_id, plan)
    return _changed(ctx, read_run(ctx, run_id))


def assignment(ctx, run_id, *, controller=False):
    row = _row(ctx, run_id)
    if not row["trusted_runner_principal"]:
        raise missing()
    if controller and row["trusted_runner_principal"] != ctx.service_identity:
        raise forbidden()
    return s.RunnerAssignmentView(
        run_id=run_id, runner_principal=row["trusted_runner_principal"], assigned_at=row["runner_assigned_at"]
    )


def require_assignable_controller(ctx, run_id, principal):
    _row(ctx, run_id)
    grant = ctx.settings.phase_b_credentials.get(principal)
    if (
        not grant
        or "runner-control" not in grant.capabilities
        or str(run_id) not in grant.resource_ids
    ):
        raise forbidden()
    require_service_pool(ctx.db, ctx.pool_id, f"phase-b:{principal}")


def assign(ctx, run_id, payload):
    row = _row(ctx, run_id)
    if row["state"] != "QUEUED" or not row["binding"] or row["trusted_runner_principal"]:
        raise conflict("Run is not awaiting a runner assignment")
    ctx.db.execute(
        """UPDATE core.verification_runs SET trusted_runner_principal=%s,runner_assigned_at=now()
                      WHERE run_id=%s""",
        (payload.runner_principal, run_id),
    )
    return assignment(ctx, run_id)


def start(ctx, run_id, payload):
    assignment(ctx, run_id, controller=True)
    run = read_run(ctx, run_id)
    if payload.runner_principal != ctx.service_identity:
        raise forbidden()
    if run.status != "QUEUED" or payload.candidate_commit_sha != run.candidate_commit_sha:
        raise conflict("Run is not queued for this candidate")
    ensure_current(ctx, run_id)
    ctx.db.execute(
        "UPDATE core.verification_runs SET state='RUNNING',checks_started_at=%s WHERE run_id=%s",
        (payload.started_at, run_id),
    )
    return _changed(ctx, read_run(ctx, run_id))


def authorize_cancel(ctx, run_id):
    run = read_run(ctx, run_id)
    if not ctx.service_identity and ctx.actor != run.requested_by and not role_allows(ctx.role, "REVIEWER"):
        raise forbidden()
    return run


def cancel(ctx, run_id, payload):
    run = authorize_cancel(ctx, run_id)
    if run.status not in ("QUEUED", "RUNNING", "WAITING_EVIDENCE", "CANCELLED"):
        raise conflict("Terminal run cannot be cancelled")
    if run.status == "CANCELLED":
        return run
    ctx.db.execute(
        """UPDATE core.verification_runs SET state='CANCELLED',cancelled_by=%s,cancellation_reason=%s,
           cancelled_at=now() WHERE run_id=%s""",
        (ctx.principal, payload.reason, run_id),
    )
    return _changed(ctx, read_run(ctx, run_id))


def submit_result(ctx, run_id, result):
    assignment(ctx, run_id, controller=True)
    row = _row(ctx, run_id)
    run = _view(row)
    if result.run_id != run.run_id or result.candidate_commit_sha != run.candidate_commit_sha:
        raise conflict("Result differs from assigned run")
    prestart = isinstance(result, s.PreStartFailureResult)
    if run.status != "CANCELLED" and run.status != ("QUEUED" if prestart else "RUNNING"):
        raise conflict("Result is incompatible with run state")
    if prestart and row["checks_started_at"] or not prestart and not row["checks_started_at"]:
        raise conflict("Result contradicts check start history")
    if not prestart:
        if (result.context_pack_id, result.binding_manifest_hash, result.plan_hash) != (
            run.request.context_pack_id,
            run.binding_manifest_hash,
            run.plan_hash,
        ) or not result.executed:
            raise conflict("Result does not describe the executed checks")
        plan = verification.read_plan(ctx.as_user(run.requested_by), run.request.plan_id)
        expected = {
            c.check_id: c.suite_version_id for c in plan.definition.checks if c.evidence_kind == "AUTOMATED"
        }
        if {c.check_id for c in result.checks} != expected.keys() or {
            r.check_id: r.test_suite_version for r in result.check_environment_records
        } != expected:
            raise conflict("Result check set or suite differs from approved plan")
        _artifact(ctx, result.log_artifact_id, "TEST_LOG", run, run.candidate_commit_sha)
        for check in result.checks:
            _artifact(ctx, check.evidence_artifact_id, "EVIDENCE", run, run.candidate_commit_sha)
    saved = ctx.db.execute(
        """INSERT INTO core.verification_results(run_id,authenticated_principal,result) VALUES(%s,%s,%s)
        ON CONFLICT DO NOTHING RETURNING run_id""",
        (run_id, ctx.service_identity, _json(result)),
    ).fetchone()
    if not saved:
        raise conflict("Result is already recorded")
    if run.status != "CANCELLED" and ctx.lifecycle == "DELETING":
        ctx.db.execute("""
            UPDATE core.verification_runs SET state='CANCELLED',cancelled_by=%s,
                cancellation_reason='Pool deletion',cancelled_at=clock_timestamp() WHERE run_id=%s
        """, (ctx.principal, run_id))
    elif run.status != "CANCELLED":
        if prestart:
            ctx.db.execute(
                "UPDATE core.verification_runs SET state='FAILED',failure_reason='PRE_START_FAILURE' WHERE run_id=%s",
                (run_id,),
            )
        else:
            _aggregate(ctx, run_id, plan)
    return _changed(ctx, read_run(ctx, run_id))


def manual(ctx, run_id, payload):
    run = read_run(ctx, run_id)
    if not run.candidate_commit_sha or run.status not in (
        "QUEUED",
        "RUNNING",
        "WAITING_EVIDENCE",
        "CANCELLED",
    ):
        raise conflict("Run cannot accept manual evidence")
    authors = source_authors(ctx, run_id)
    if not authors or ctx.actor in authors:
        raise forbidden()
    if run.evidence_scope_hashes.get(payload.check_id) != payload.attested_scope_hash:
        raise conflict("Manual evidence scope differs from candidate")
    _artifact(ctx, payload.evidence_artifact_id, "EVIDENCE", run, run.candidate_commit_sha)
    run_evidence.require_replacement(ctx, run_id, payload)
    saved = ctx.db.execute(
        """INSERT INTO core.manual_evidence(run_id,check_id,actor_user_id,payload,replaces_evidence_id)
        VALUES(%s,%s,%s,%s,%s)
        ON CONFLICT DO NOTHING RETURNING evidence_id,recorded_at""",
        (run_id, payload.check_id, ctx.actor, _json(payload), payload.replaces_evidence_id),
    ).fetchone()
    if not saved:
        raise conflict("Manual evidence already recorded")
    if run.status != "CANCELLED":
        _aggregate(ctx, run_id, verification.read_plan(ctx, run.request.plan_id))
    _changed(ctx, run)
    return s.ManualEvidenceView(
        evidence_id=saved[0],
        recorded_at=saved[1],
        run_id=run_id,
        check_id=payload.check_id,
        outcome=payload.outcome,
        actor_user_id=ctx.actor,
        attested_scope_hash=payload.attested_scope_hash,
        replaces_evidence_id=payload.replaces_evidence_id,
    )


def _aggregate(ctx, run_id, plan):
    run = read_run(ctx, run_id)
    evidence = run_evidence.collect(ctx, run_id)
    evidence.schedule(ctx)
    result, checks = evidence.result, evidence.checks
    if any(evidence.failure(check) for check in checks):
        ctx.db.execute("UPDATE core.verification_runs SET state='FAILED' WHERE run_id=%s", (run_id,))
        return
    if evidence.pending(plan):
        if result:
            ctx.db.execute(
                "UPDATE core.verification_runs SET state='WAITING_EVIDENCE' WHERE run_id=%s", (run_id,)
            )
        return
    req = run.request
    stamp = s.VerificationStamp(
        verification_id=uuid4(),
        run_id=run_id,
        task_node_id=req.task_node_id,
        context_pack_id=req.context_pack_id,
        binding_manifest_hash=run.binding_manifest_hash,
        plan_id=req.plan_id,
        plan_hash=run.plan_hash,
        change_scope_hash=run.change_scope_hash,
        repository_id=req.repository_id,
        source_commit_sha=req.source_commit_sha,
        target_branch=req.target_branch,
        expected_target_head_sha=req.expected_target_head_sha,
        candidate_commit_sha=run.candidate_commit_sha,
        checks=sorted(checks, key=lambda c: c.check_id),
        evidence_kinds=sorted({c.evidence_kind for c in checks}),
        verified_at=datetime.now(UTC),
        check_environment_records=result.check_environment_records if result else [],
    )
    ctx.db.execute(
        "INSERT INTO core.verification_records VALUES(%s,%s,%s,%s,%s)",
        (stamp.verification_id, ctx.pool_id, req.task_node_id, run_id, _json(stamp)),
    )
    assessment = None
    if req.revalidate_review_id:
        row = _row(ctx, run_id)
        binding = s.CandidateBindingRequest.model_validate(row["binding"])
        _, assessment = _assessment(
            ctx, run, binding, True, row["project_wide_build_config_dependency_files_changed"]
        )
    ctx.db.execute(
        "UPDATE core.verification_runs SET state='COMPLETED',assessment=%s WHERE run_id=%s",
        (_json(assessment) if assessment else None, run_id),
    )


def reassess_evidence(ctx, artifact_id):
    # Scans and submissions share the pool write lock. Never revisit a terminal run.
    rows = ctx.db.execute("""
        SELECT r.run_id, r.requested_by, r.requested_membership_revision, r.plan_id, r.task_node_id
        FROM core.verification_runs r LEFT JOIN core.verification_results v USING(run_id)
        WHERE r.pool_id=%s AND r.state='WAITING_EVIDENCE' AND (
            v.result->>'log_artifact_id'=%s
            OR v.result->'checks' @> jsonb_build_array(jsonb_build_object('evidence_artifact_id',%s::text))
            OR EXISTS (SELECT FROM core.manual_evidence e WHERE e.run_id=r.run_id
                       AND e.payload->>'evidence_artifact_id'=%s)
        )
    """, (ctx.pool_id, artifact_id, artifact_id, artifact_id)).fetchall()
    for run_id, requester, revision, plan_id, task_id in rows:
        try:
            with ctx.db.transaction():
                reader = ctx.as_user(requester, minimum="DEVELOPER", expected_revision=revision)
                _aggregate(reader, run_id, verification.read_plan(reader, plan_id))
                _changed(reader, read_run(reader, run_id))
        except DomainError as exc:
            if exc.status not in (403, 404, 409):
                raise
            # A revoked delegation or obsolete binding must not roll back the scan.
            ctx.db.execute("""
                UPDATE core.verification_runs SET state='CANCELLED', cancelled_at=now(),
                    cancelled_by=%s, cancellation_reason='Verification context changed during evidence review'
                WHERE run_id=%s
            """, (ctx.principal, run_id))
            _event(ctx, task_id, kind="VERIFICATION_CHANGED", resource_id=run_id)


def read_stamp(ctx, run_id):
    run = read_run(ctx, run_id)
    row = ctx.db.execute(
        "SELECT stamp FROM core.verification_records WHERE pool_id=%s AND run_id=%s", (ctx.pool_id, run_id)
    ).fetchone()
    if row:
        return _stored_stamp(row[0])
    details = {
        "reason": "REQUIRED_CHECK_FAILED" if run.status in ("FAILED", "CANCELLED") else "CHECKS_IN_PROGRESS"
    }
    if run.failure_reason:
        details = {"run_status": "FAILED", "failure_reason": run.failure_reason}
    raise DomainError(
        409, s.ErrorCode.STAMP_UNAVAILABLE, "Verification stamp is unavailable", details=details
    )


def _stored_stamp(data):
    model = s.VerificationStamp if "check_environment_records" in data else s.LegacyVerificationStamp
    return model.model_validate(data)


def stamp_by_id(ctx, verification_id):
    row = ctx.db.execute(
        "SELECT run_id,stamp FROM core.verification_records WHERE pool_id=%s AND verification_id=%s",
        (ctx.pool_id, verification_id),
    ).fetchone()
    if not row:
        raise missing()
    read_run(ctx, row[0])
    return _stored_stamp(row[1])
