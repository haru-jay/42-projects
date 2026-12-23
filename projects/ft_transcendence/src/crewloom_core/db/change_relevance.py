"""Classify changes using current, readable task dependencies and pinned verification facts."""
import re
from collections import defaultdict
from pathlib import PurePosixPath

from crewloom_core.api.access import DomainError
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import artifacts, knowledge, packs, reviews, runs, verification


def _visible_bindings(ctx, task_id, requirements_revision):
    # A flow branch reveals its contract only if its destination is also readable.
    # UNION terminates cycles and retains independently visible routes to the same node.
    return dict(ctx.db.execute("""
        WITH RECURSIVE visible AS (
            SELECT node_id,current_revision FROM core.node_visibility
            WHERE pool_id=%(pool)s AND NOT archived AND min_role=ANY(%(roles)s)
        ), binding(node_id) AS (
            SELECT i.node_id FROM core.task_requirement_items i JOIN visible v USING(node_id)
            WHERE i.pool_id=%(pool)s AND i.task_node_id=%(task)s AND i.requirements_revision=%(revision)s
            UNION
            SELECT v.node_id FROM binding b JOIN core.graph_edges e ON e.source_node_id=b.node_id
            JOIN visible v ON v.node_id=e.target_node_id
            WHERE e.pool_id=%(pool)s AND e.relation_type='REQUIRES_CONTRACT'
              AND (e.branch_destination IS NULL OR e.branch_destination IN (SELECT node_id FROM visible))
        )
        SELECT node_id,current_revision FROM binding JOIN visible USING(node_id)
    """, {"pool": ctx.pool_id, "roles": knowledge._roles(ctx), "task": task_id, "revision": requirements_revision}))


def _valid_path(path):
    return (path and len(path) <= 1024 and not re.search(r"[:\\\x00-\x1f\x7f]", path)
            and not {"", ".", ".."}.intersection(path.split("/")))


def _change_sides(change):
    """Keep the side on which a path actually existed, including a rename's old name."""
    before, after = change.from_commit_sha, change.to_commit_sha
    if before == after or len(before) != len(after):
        return []
    sides = []
    seen = set()
    for item in change.changed_paths:
        if not _valid_path(item.path) or item.path in seen:
            return []
        seen.add(item.path)
        moved = item.status in ("C", "R")
        if moved != (item.old_path is not None) or (moved and not _valid_path(item.old_path)):
            return []
        entry = []
        if item.status not in ("A", "C"):
            entry.append((before, item.old_path if moved else item.path))
        if item.status != "D":
            entry.append((after, item.path))
        sides.append(entry)
    return sides


def _suite_matches(ctx, plan, bindings, repository_id, sides):
    checks = plan.definition.checks
    suite_ids = {check.suite_version_id for check in checks if check.suite_version_id}
    suites = dict(ctx.db.execute("""
        SELECT suite_version_id,definition FROM core.test_suite_status
        WHERE pool_id=%s AND repository_id=%s AND state='APPROVED' AND suite_version_id=ANY(%s)
    """, (ctx.pool_id, repository_id, list(suite_ids))))
    pinned = defaultdict(set)
    for check in checks:
        suite = suites.get(check.suite_version_id)
        if not suite or (check.node_id is not None and check.node_id not in bindings):
            continue
        for path in suite["paths"]:
            path = path.rstrip("/")
            if _valid_path(path):
                pinned[suite["commit_sha"], path].add(check.node_id or plan.definition.task_node_id)
    matched = set()
    for paths in sides:
        file_matches = set()
        for commit, path in paths:
            file = PurePosixPath(path)
            for prefix in (file, *file.parents):
                file_matches.update(pinned.get((commit, str(prefix)), ()))
        if not file_matches:
            return []
        matched.update(file_matches)
    return sorted(matched)


def _verified_disjoint(ctx, run_id, plan, change):
    if not run_id:
        return False
    run = runs.read_run(ctx, run_id)
    assessment = run.reuse_assessment
    if (run.status != "COMPLETED" or not assessment or assessment.verdict != "REUSABLE"
            or run.request.plan_id != plan.plan_id or run.binding_manifest_hash != plan.approved_binding_manifest_hash):
        return False
    binding = runs.candidate_binding(ctx, run_id)
    impact = binding.impact_evidence
    if not impact or (impact.previous_target_head_sha, impact.current_target_head_sha) != (
        change.from_commit_sha, change.to_commit_sha
    ):
        return False
    paths = {path for item in change.changed_paths for path in (item.path, item.old_path) if path}
    if paths != set(impact.target_changed_paths):
        return False
    # Candidate binding verified the immutable attestation digest and impact hash.
    # Recheck its scope and any live document restrictions before using the stored assessment.
    evidence_id = binding.classification_evidence_id
    if evidence_id != assessment.evidence_artifact_id:
        return False
    _, kind, state, repository_id, commit = artifacts.source(ctx, evidence_id)
    if (kind, repository_id, commit) != ("EVIDENCE", run.request.repository_id, run.candidate_commit_sha):
        return False
    if state == "QUARANTINED":
        return False
    artifacts.check_document(ctx, evidence_id, importing=True)
    _, valid = reviews.revalidation_source(ctx, run.request.revalidate_review_id, candidate_run_id=run_id)
    return valid


def _code_result(ctx, task_id, change, bindings, unknown):
    sides = _change_sides(change)
    if not sides:
        return unknown
    # The wire format carries no repository ID. Do not attribute a path to a repository
    # when the pool has multiple registered repositories.
    repositories = ctx.db.execute("""
        SELECT repository_id,state FROM core.repositories WHERE pool_id=%s LIMIT 2
    """, (ctx.pool_id,)).fetchall()
    if len(repositories) != 1 or repositories[0][1] != "READY":
        return unknown
    row = ctx.db.execute("""
        SELECT p.plan_id,t.active_run_id FROM core.task_approved_plans p JOIN core.tasks t USING(pool_id,task_node_id)
        WHERE p.pool_id=%s AND p.task_node_id=%s
    """, (ctx.pool_id, task_id)).fetchone()
    if not row:
        return unknown
    try:
        plan = verification.read_plan(ctx, row[0])
        if plan.state != "APPROVED" or plan.missing_requirements:
            return unknown
        matched = _suite_matches(ctx, plan, bindings, repositories[0][0], sides)
        if matched:
            return s.TaskChangeRelevanceView(task_node_id=task_id, classification="CONTRACT_OR_BUILD",
                matched_node_ids=matched, reason_summary="The change touches a pinned path of a required check.")
        if (all(c.node_id is None or c.node_id in bindings for c in plan.definition.checks)
                and _verified_disjoint(ctx, row[1], plan, change)):
            return s.TaskChangeRelevanceView(task_node_id=task_id, classification="LOW_RELEVANCE",
                reason_summary="Verified dependency analysis covers this change and finds the task scope disjoint.")
    except DomainError as exc:
        if exc.status not in (403, 404):
            raise
    return unknown


def classify(ctx, task_id, change):
    revision, state = packs.task_requirements(ctx, task_id)
    unknown = s.TaskChangeRelevanceView(task_node_id=task_id, classification="UNDETERMINED")
    if state != "APPROVED":
        return unknown
    bindings = _visible_bindings(ctx, task_id, revision)
    if change.change_kind == "CODE_CHANGE":
        return _code_result(ctx, task_id, change, bindings, unknown)
    if bindings.get(change.knowledge_node_id) == change.knowledge_revision:
        return s.TaskChangeRelevanceView(task_node_id=task_id, classification="REQUIRED_GUIDANCE",
            matched_node_ids=[change.knowledge_node_id], reason_summary="The revision is currently required by the task.")
    return unknown
