from datetime import datetime, timezone

import psycopg
import pytest

from crewloom_core.contracts.shared_schemas import canonical_hash
from .phase_b import configure_grants, create_review, ok, scan


def test_source_authors_survive_revalidation_and_legacy_replay(api, verified_run, database_url, pool_id):
    stamp = verified_run["stamp"]
    command = {"verification_id": stamp["verification_id"], "task_node_id": stamp["task_node_id"]}
    pending = ok(api("POST", "/reviews", command, reviewer=True, key="original"), 201)
    path = "/reviews/" + pending["review_id"]
    # A reviewer who created the review can approve if they did not author the change.
    approval = ok(api("POST", path + "/decision", {"decision": "APPROVE"}, reviewer=True))
    candidate_authors = ["reviewer", "member-1", "other-author"]
    old = verified_run | {"attestation": verified_run["attestation"] | {"source_author_user_ids": candidate_authors}}
    result = revalidate_candidate(api, approval, old, "src/unrelated.py", False)
    current = ok(api("GET", path))
    assert result["reuse_assessment"]["verdict"] == "REAPPROVAL_REQUIRED"
    assert not current["integration_ready"]
    assert "INDEPENDENT_REVIEWER_REQUIRED" in current["invalidation_reasons"]
    assert current["decisions"] == approval["decisions"]
    for response in (pending, approval, current, ok(api("GET", "/reviews"))["items"][0]):
        assert response["source_author_user_ids"] == ["member-1"]

    with psycopg.connect(database_url) as db:
        db.execute("""
            UPDATE core.idempotency_records SET response_body=response_body-'source_author_user_ids'
            WHERE scope_key=%s AND idempotency_key='original'
        """, (pool_id,))
    assert ok(api("POST", "/reviews", command, reviewer=True, key="original"), 201) == pending
    latest = current["latest_candidate_stamp"]
    prepare = {"review_id": current["review_id"], "verification_id": latest["verification_id"],
               "expected_target_head_sha": latest["expected_target_head_sha"]}
    refused = api("POST", "/merge-operations/prepare", prepare, reviewer=True)
    assert (refused.status_code, refused.json()["error_code"]) == (409, "REAPPROVAL_REQUIRED")
    fresh = create_review(api, latest)
    assert fresh["source_author_user_ids"] == candidate_authors
    fresh_path = "/reviews/" + fresh["review_id"]
    for reviewer in (False, True):
        assert api("POST", fresh_path + "/decision", {"decision": "APPROVE"}, reviewer=reviewer).status_code == 403
    assert ok(api("GET", fresh_path))["decisions"] == []


def test_source_author_check_also_requires_live_reviewer_authority(api, verified_run, sync_headers, actor_headers):
    review = create_review(api, verified_run["stamp"])
    path = "/reviews/" + review["review_id"]
    ok(api("POST", "/actors/sync", {
        "membership_revision": 2,
        "actor": {"user_id": "reviewer", "display_name": "R", "role": "DEVELOPER"},
    }, headers=sync_headers()))
    for headers in (actor_headers("reviewer", "REVIEWER"), actor_headers("reviewer", "DEVELOPER", 2)):
        assert api("POST", path + "/decision", {"decision": "APPROVE"}, headers=headers).status_code == 403
    assert ok(api("GET", path))["decisions"] == []


def test_auto_proposal_policy_is_independent_of_integration_reservation(api, request):
    ok(api("PUT", "/policy", {"expected_revision": 1, "policy": {"module_contract_change": "AUTO"}}))
    # The verification and its approval must both be issued under the updated policy.
    review = request.getfixturevalue("approved_review")
    stamp = review["original_verification_stamp"]
    ok(api("POST", "/merge-operations/prepare", {
        "review_id": review["review_id"], "verification_id": stamp["verification_id"],
        "expected_target_head_sha": stamp["expected_target_head_sha"],
    }, reviewer=True), 201)
    proposal = ok(api("POST", "/proposals", {
        "target_node_id": "root", "base_revision": 1,
        "proposed_content": {"title": "Revised", "content_markdown": "Clarification"},
        "change_reason": "Document change",
    }), 201)
    assert proposal["status"] == "WAITING_INTEGRATION"
    assert (proposal["effective_policy_mode"], proposal["effective_policy_revision"]) == ("AUTO", 2)


def test_original_decision_snapshot_separation_and_revocation(api, verified_run, pool_id, monkeypatch):
    stamp = verified_run["stamp"]
    pending = create_review(api, stamp)
    path = "/reviews/" + pending["review_id"]
    assert pending["review_round"] == 1 and pending["decision"] == "PENDING"
    assert pending["original_verification_stamp"] == pending["latest_candidate_stamp"] == stamp
    assert api("POST", path + "/decision", {"decision": "APPROVE"}).status_code == 403
    approval = ok(api("POST", path + "/decision", {"decision": "APPROVE"}, reviewer=True, key="approve"))
    assert approval["integration_ready"] and approval["approval_valid"]
    assert approval["decisions"][0]["actor"]["user_id"] == "reviewer"
    body = {"body": "Checked the requirement", "node_id": "contract", "file_path": "src/export.py", "line": 5}
    assert api("POST", path + "/comments", body | {"file_path": "outside/secrets.md"}).status_code == 404
    comment = ok(api("POST", path + "/comments", body, reviewer=True, key="comment"))
    assert comment["author"]["user_id"] == "reviewer"
    assert ok(api("GET", path))["comments"] == [comment]
    service = {"X-Internal-Service-Key": "review-worker-key", "X-Request-Id": "worker-read"}
    grant = {
        "key": "review-worker-key",
        "capabilities": ["integration-read"],
        "pool_ids": [pool_id],
        "repository_ids": [stamp["repository_id"]],
        "resource_ids": [],
    }
    configure_grants(monkeypatch, {"review-worker": grant})
    assert api("GET", path, headers=service).status_code in (403, 404)
    grant["resource_ids"] = [pending["review_id"]]
    configure_grants(monkeypatch, {"review-worker": grant})
    assert ok(api("GET", path, headers=service))["integration_ready"]
    revoked = ok(
        api("POST", path + "/decision", {"decision": "REVOKE", "comment": "Withdraw approval"}, reviewer=True)
    )
    assert not revoked["approval_valid"] and not revoked["integration_ready"]
    assert [d["decision"] for d in revoked["decisions"]] == ["APPROVE", "REVOKE"]
    assert (
        ok(api("POST", path + "/decision", {"decision": "APPROVE"}, reviewer=True, key="approve")) == approval
    )
    assert revoked["original_verification_stamp"] == stamp
    assert ok(api("GET", "/reviews?status=REVOKED"))["items"] == [revoked]


def test_review_access_and_replay_follow_live_bound_nodes(api, verified_run):
    stamp = verified_run["stamp"]
    command = {"verification_id": stamp["verification_id"], "task_node_id": stamp["task_node_id"]}
    pending = ok(api("POST", "/reviews", command, reviewer=True, key="create"), 201)
    path = "/reviews/" + pending["review_id"]
    body = {"body": "Looks good", "node_id": "contract"}
    ok(api("POST", path + "/comments", body, reviewer=True, key="comment"))
    ok(api("PATCH", "/nodes/contract/access", {"expected_min_role": "GUEST", "min_role": "ADMIN"}))
    assert api("GET", path, reviewer=True).status_code in (403, 404)
    assert ok(api("GET", "/reviews", reviewer=True))["items"] == []
    assert api("POST", "/reviews", command, reviewer=True, key="create").status_code in (403, 404)
    assert api("POST", path + "/comments", body, reviewer=True, key="comment").status_code in (403, 404)


def test_changed_requirements_preserve_signed_review_history(api, approved_review):
    path = "/reviews/" + approved_review["review_id"]
    ok(
        api(
            "PUT",
            "/tasks/task/requirements",
            {
                "expected_requirements_revision": 2,
                "state": "APPROVED",
                "binding_node_ids": ["root"],
                "reason": "Changed requirements",
            },
        )
    )
    obsolete = ok(api("GET", path))
    assert obsolete["decision"] == "APPROVED"
    assert obsolete["decisions"] == approved_review["decisions"]
    assert obsolete["original_verification_stamp"] == approved_review["original_verification_stamp"]
    assert not obsolete["approval_valid"] and not obsolete["integration_ready"]


@pytest.mark.parametrize(
    ("target_path", "shared_files_changed", "verdict"),
    [
        ("src/unrelated.py", False, "REUSABLE"),
        ("src/export.py", False, "REAPPROVAL_REQUIRED"),
        ("tools/project_rules.star", None, "REAPPROVAL_REQUIRED"),
        ("tools/project_rules.star", True, "REAPPROVAL_REQUIRED"),
        ("Makefile", False, "REAPPROVAL_REQUIRED"),
    ],
)
def test_new_verified_candidate_keeps_original_human_decision(
    api, approved_review, verified_run, target_path, shared_files_changed, verdict
):
    completed = revalidate_candidate(api, approved_review, verified_run, target_path, shared_files_changed)
    assert completed["reuse_assessment"]["verdict"] == verdict
    review = ok(api("GET", "/reviews/" + approved_review["review_id"]))
    assert (
        review["original_verification_stamp"] == verified_run["stamp"]
        and review["decisions"] == approved_review["decisions"]
    )
    assert review["latest_candidate_stamp"]["candidate_commit_sha"] == "e" * 40
    assert review["integration_ready"] == (verdict == "REUSABLE")
    if verdict == "REAPPROVAL_REQUIRED":
        fresh = ok(
            api("POST", "/reviews", dict(
                task_node_id=verified_run["request"]["task_node_id"],
                verification_id=review["latest_candidate_stamp"]["verification_id"],
            )), 201,
        )
        assert fresh["review_round"] == 2 and fresh["decision"] == "PENDING"


@pytest.mark.parametrize(
    ("impact_fields", "reason"),
    [
        ({"target_is_descendant": False}, "TARGET_NOT_DESCENDANT"),
        ({"analysis_scope": "PARTIAL"}, "INCOMPLETE_COVERAGE"),
    ],
)
def test_empty_target_diff_can_still_require_a_new_review(api, approved_review, verified_run, impact_fields, reason):
    completed = revalidate_candidate(api, approved_review, verified_run, None, False, impact_fields=impact_fields)
    assert completed["reuse_assessment"]["reasons"] == [reason]
    assert completed["reuse_assessment"]["verdict"] == "REAPPROVAL_REQUIRED"
    review = ok(api("GET", "/reviews/" + approved_review["review_id"]))
    assert not review["integration_ready"]
    fresh = create_review(api, review["latest_candidate_stamp"])
    assert fresh["review_round"] == 2 and fresh["decision"] == "PENDING"


def test_bind_revalidates_hash_and_commits_before_accepting_evidence(api, approved_review, verified_run):
    run, binding, attestation = revalidation_inputs(api, approved_review, verified_run, [], False)
    path = f"/verification-runs/{run['run_id']}"
    evidence = binding["impact_evidence"]
    candidate = binding["candidate_commit_sha"]

    def bind(impact, classification):
        artifact_id = verified_run["register"]("EVIDENCE", candidate, classification)
        return api("POST", path + "/bind-candidate",
                   binding | {"impact_evidence": impact, "classification_evidence_id": artifact_id},
                   headers=verified_run["headers"]("binder"))

    # The artifact and submitted hash still agree, but the normalized input has changed.
    assert bind(evidence | {"analyzer_source": "다른 분석기"}, attestation).status_code == 422
    for field, status in [("previous_target_head_sha", 409), ("current_target_head_sha", 409),
                          ("candidate_commit_sha", 422)]:
        other = evidence | {field: "f" * 40}
        other["evidence_hash"] = canonical_hash({k: v for k, v in other.items() if k != "evidence_hash"})
        assert bind(other, attestation | {"impact_evidence_hash": other["evidence_hash"]}).status_code == status
    for field in ("expected_target_head_sha", "candidate_commit_sha", "impact_evidence_hash"):
        assert bind(evidence, attestation | {field: "f" * len(attestation[field])}).status_code == 409
    assert ok(api("GET", path))["candidate_commit_sha"] is None
    # The digest includes the model default [] even when the sender omits the field.
    without_default = {k: v for k, v in evidence.items() if k != "uncovered_paths"}
    assert ok(bind(without_default, attestation))["candidate_commit_sha"] == candidate


def test_prepare_compares_recorded_environment_to_approved_suite(api, approved_review, verified_run):
    observed = "f" * 64
    environment = verified_run["stamp"]["check_environment_records"][0] | {"environment_digest": observed}
    completed = revalidate_candidate(api, approved_review, verified_run, "unrelated.py", False,
                                     check_environments=[environment])
    stamp = ok(api("GET", f"/verification-runs/{completed['run_id']}/stamp"))
    assert stamp["check_environment_records"] == [environment]
    review = ok(api("GET", "/reviews/" + approved_review["review_id"]))
    assert not review["integration_ready"]
    assert "ENVIRONMENT_DIGEST_MISMATCH" in review["invalidation_reasons"]
    response = api("POST", "/merge-operations/prepare", {
        "review_id": review["review_id"],
        "verification_id": stamp["verification_id"],
        "expected_target_head_sha": stamp["expected_target_head_sha"],
    }, reviewer=True)
    assert response.status_code == 409
    assert response.json()["error_code"] == "ENVIRONMENT_DIGEST_MISMATCH"


def revalidation_inputs(api, approved_review, old, target_paths, shared_files_changed, impact_fields=None):
    review_id = approved_review["review_id"]
    target = "d" * 40
    candidate = "e" * 40
    request = old["request"] | {"revalidate_review_id": review_id, "expected_target_head_sha": target}
    run = ok(api("POST", "/verification-runs", request), 202)
    old["grant_run"](run["run_id"])
    impact = dict(
        repository_id=old["repo"],
        target_branch=request["target_branch"],
        source_commit_sha=request["source_commit_sha"],
        previous_target_head_sha=old["stamp"]["expected_target_head_sha"],
        current_target_head_sha=target,
        candidate_commit_sha=candidate,
        target_is_descendant=True,
        conflict_resolved=False,
        changed_paths=["src/export.py"],
        target_changed_paths=target_paths,
        impacted_paths=["src/export.py"],
        analysis_scope="FULL_DEPENDENCY_GRAPH",
        analyzed_relations=["imports"],
        uncovered_paths=[],
        analyzer_source="repo-adapter",
    ) | (impact_fields or {})
    impact["evidence_hash"] = canonical_hash(impact)
    classification = old["attestation"] | dict(
        expected_target_head_sha=target,
        candidate_commit_sha=candidate,
        impact_evidence_hash=impact["evidence_hash"],
    )
    if shared_files_changed is not None:
        classification["project_wide_build_config_dependency_files_changed"] = shared_files_changed
    binding = old["binding"] | dict(
        candidate_commit_sha=candidate,
        target_changed_paths=target_paths,
        candidate_artifact_id=old["register"]("CANDIDATE", candidate),
        impact_evidence=impact,
    )
    return run, binding, classification


def revalidate_candidate(api, approved_review, old, target_path, shared_files_changed, *,
                         impact_fields=None, check_environments=None):
    run, binding, classification = revalidation_inputs(
        api, approved_review, old, [target_path] if target_path else [], shared_files_changed, impact_fields
    )
    candidate = binding["candidate_commit_sha"]
    binding["classification_evidence_id"] = old["register"]("EVIDENCE", candidate, classification)
    path = "/verification-runs/" + run["run_id"]
    headers = old["headers"]
    ok(api("POST", path + "/bind-candidate", binding, headers=headers("binder")))
    ok(api("POST", path + "/runner-assignment", {"runner_principal": "control"}, headers=headers("coord")))
    ok(
        api(
            "POST",
            path + "/start",
            dict(
                candidate_commit_sha=candidate,
                runner_principal="control",
                started_at=datetime.now(timezone.utc).isoformat(),
            ),
            headers=headers("control"),
        )
    )
    result = dict(
        run_id=run["run_id"],
        candidate_commit_sha=candidate,
        context_pack_id=run["request"]["context_pack_id"],
        binding_manifest_hash=run["binding_manifest_hash"],
        plan_hash=run["plan_hash"],
        executed=True,
        clean_checkout=True,
        exit_code=0,
        completed_at=datetime.now(timezone.utc).isoformat(),
        checks=[
            dict(
                check_id="auto", outcome="PASSED", evidence_artifact_id=old["register"]("EVIDENCE", candidate)
            )
        ],
        log_artifact_id=old["register"]("TEST_LOG", candidate),
        check_environment_records=old["stamp"]["check_environment_records"]
        if check_environments is None else check_environments,
    )
    scan(api, result["log_artifact_id"])
    scan(api, result["checks"][0]["evidence_artifact_id"])
    return ok(api("PUT", path + "/result", result, headers=headers("control")))


def test_review_policy_revision_requires_new_approval(api, approved_review):
    policy = ok(api("GET", "/policy"))
    ok(
        api(
            "PUT",
            "/policy",
            {"expected_revision": policy["revision"], "policy": policy["policy"], "review_reuse": "NEVER"},
        )
    )
    view = ok(api("GET", "/reviews/" + approved_review["review_id"]))
    assert not view["approval_valid"] and not view["integration_ready"]
    assert "APPROVAL_SCOPE_CHANGED" in view["invalidation_reasons"]
    assert view["decisions"] == approved_review["decisions"]


def test_live_reviewer_demotion_leaves_decision_history_readable(api, approved_review, sync_headers):
    ok(
        api(
            "POST",
            "/actors/sync",
            {
                "membership_revision": 2,
                "actor": {"user_id": "reviewer", "display_name": "R", "role": "DEVELOPER"},
            },
            headers=sync_headers(),
        )
    )
    view = ok(api("GET", "/reviews/" + approved_review["review_id"]))
    assert "REVIEWER_ACCESS_CHANGED" in view["invalidation_reasons"]
    assert view["decision"] == "APPROVED" and view["decisions"] == approved_review["decisions"]
    assert not view["approval_valid"] and not view["integration_ready"]


def test_reserved_task_blocks_new_round_and_allows_revocation(
    api, approved_review, verified_run, pool_id, monkeypatch
):
    stamp = verified_run["stamp"]
    review_id = approved_review["review_id"]
    headers = verified_run["headers"]
    repo = verified_run["repo"]
    ok(
        api(
            "POST",
            f"/repositories/{repo}/probe-result",
            {
                "object_format": "sha1",
                "state": "READY",
                "capabilities": ["VERIFICATION", "REF_CAS", "FENCE"],
            },
            headers=headers("adapter"),
        )
    )
    writer = {
        "key": "test-writer",
        "capabilities": ["integration-write"],
        "pool_ids": [pool_id],
        "repository_ids": [repo],
        "resource_ids": [review_id],
    }
    configure_grants(monkeypatch, verified_run["grants"] | {"writer": writer})
    operation = ok(
        api(
            "POST",
            "/merge-operations/prepare",
            {
                "review_id": review_id,
                "verification_id": stamp["verification_id"],
                "expected_target_head_sha": stamp["expected_target_head_sha"],
            },
            reviewer=True,
        ),
        201,
    )
    path = "/merge-operations/" + operation["operation_id"]
    assert ok(api("POST", path + "/start", headers=headers("writer")))["state"] == "EXECUTING"
    blocked = api(
        "POST",
        "/reviews",
        {"task_node_id": stamp["task_node_id"], "verification_id": stamp["verification_id"]},
    )
    assert blocked.status_code == 409 and blocked.json()["error_code"] == "INTEGRATION_BUSY"
    review = ok(api("POST", "/reviews/" + review_id + "/decision", {"decision": "REVOKE"}, reviewer=True))
    assert review["decision"] == "REVOKED"
    assert ok(api("GET", path))["state"] == "CANCEL_REQUESTED"


def test_archived_comment_location_hidden_on_reads_and_replay(api, approved_review):
    path = "/reviews/" + approved_review["review_id"]
    ok(
        api(
            "POST",
            "/nodes",
            {
                "node_id": "related",
                "node_type": "CONTRACT",
                "change_reason": "Reference",
                "content": {"title": "Notes", "content_markdown": ""},
            },
        ),
        201,
    )
    body = {"body": "Refer to notes", "node_id": "related"}
    ok(api("POST", path + "/comments", body, reviewer=True, key="location"))
    ok(api("POST", "/nodes/related/archive", {"expected_current_revision": 1, "reason": "Obsolete"}))
    assert ok(api("GET", path, reviewer=True))["comments"] == []
    assert api("POST", path + "/comments", body, reviewer=True, key="location").status_code == 404
