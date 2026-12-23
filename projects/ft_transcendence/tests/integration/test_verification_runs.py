from datetime import UTC, datetime
from uuid import uuid4

import pytest

from .phase_b import configure_grants, ok, scan, service_headers


def test_absent_plan_prevents_run(api):
    ok(api("POST", "/tasks", {"task_node_id": "task", "title": "Task", "description": ""}), 201)
    request = {
        "task_node_id": "task",
        "context_pack_id": str(uuid4()),
        "plan_id": str(uuid4()),
        "repository_id": "repo",
        "review_base_commit_sha": "1" * 40,
        "source_commit_sha": "2" * 40,
        "target_branch": "main",
        "expected_target_head_sha": "3" * 40,
    }
    response = api("POST", "/verification-runs", request)
    assert response.status_code == 409
    assert response.json()["error_code"] == "PLAN_NOT_READY"
    assert response.json()["details"]["missing_requirements"] == ["APPROVED_PLAN_REQUIRED"]


def test_automated_stamp_binds_suite_and_candidate(verified_run):
    stamp = verified_run["stamp"]
    assert stamp["candidate_commit_sha"] == verified_run["binding"]["candidate_commit_sha"]
    assert (
        stamp["check_environment_records"][0]["test_suite_version"]
        == verified_run["suite"]["suite_version_id"]
    )


def test_terminal_prestart_failure(api, run_setup):
    path, run, sha = run_setup["path"], run_setup["run"], run_setup["binding"]["candidate_commit_sha"]
    now = datetime.now(UTC).isoformat()
    result = {
        "run_id": run["run_id"],
        "candidate_commit_sha": sha,
        "executed": False,
        "failure_reason": "PRE_START_FAILURE",
        "completed_at": now,
    }
    reported = ok(api("PUT", path + "/result", result, headers=service_headers("control", "terminal")))
    assert reported["status"] == "FAILED"
    assert (
        ok(api("PUT", path + "/result", result, headers=service_headers("control", "terminal"))) == reported
    )
    assert (
        api(
            "POST",
            path + "/start",
            {"runner_principal": "control", "candidate_commit_sha": sha, "started_at": now},
            headers=service_headers("control"),
        ).status_code
        == 409
    )
    assert api("GET", path + "/stamp").json()["details"] == {
        "run_status": "FAILED",
        "failure_reason": "PRE_START_FAILURE",
    }


@pytest.mark.parametrize("scope", ["SOURCE_CHANGE", "CANDIDATE"])
def test_document_checks_require_real_classification_and_independent_scoped_evidence(
    api, run_setup, database_url, scope
):
    data = run_setup
    ok(
        api(
            "POST",
            "/tasks",
            {"task_node_id": "docs", "title": "Guide", "description": "", "work_kind": "DOCUMENTATION"},
        ),
        201,
    )
    ok(
        api(
            "PUT",
            "/tasks/docs/requirements",
            {
                "expected_requirements_revision": 1,
                "state": "APPROVED",
                "binding_node_ids": ["root"],
                "reason": "Guide criteria",
            },
        )
    )
    manual = {
        "check_id": "read",
        "evidence_kind": "MANUAL",
        "node_id": "contract",
        "criterion_id": "utf8",
        "instruction": "Check release guide",
        "scope": scope,
    }
    plan = ok(
        api(
            "POST",
            "/verification-plans",
            {
                "task_node_id": "docs",
                "work_kind": "DOCUMENTATION",
                "reason": "Read guide",
                "checks": [manual],
                "document_path_allowlist": ["docs/*"],
            },
        ),
        201,
    )
    ok(api("POST", f"/verification-plans/{plan['plan_id']}/decision", {"decision": "APPROVE"}, reviewer=True))
    pack = ok(api("POST", "/context-packs/compile", {"task_node_id": "docs", "session_id": "docs"}), 201)
    req = data["request"] | {
        "task_node_id": "docs",
        "plan_id": plan["plan_id"],
        "context_pack_id": pack["pack_id"],
    }
    run = ok(api("POST", "/verification-runs", req), 202)
    data["grant_run"](run["run_id"])
    path = "/verification-runs/" + run["run_id"]
    sha = data["binding"]["candidate_commit_sha"]
    attestation = data["attestation"] | {
        "classification": "DOCUMENTATION",
        "changed_paths": ["docs/guide.md"],
        "unsafe_file_modes": True,
        "execution_affecting_content": False,
    }
    binding = data["binding"] | {
        "classification": "DOCUMENTATION",
        "changed_paths": attestation["changed_paths"],
    }

    def bind():
        binding["classification_evidence_id"] = data["register"]("EVIDENCE", sha, attestation)
        return api("POST", path + "/bind-candidate", binding, headers=service_headers("binder"))

    assert bind().status_code == 409
    attestation["unsafe_file_modes"] = False
    bound = ok(bind())
    assert bound["status"] == "WAITING_EVIDENCE"
    evidence = {
        "check_id": "read",
        "outcome": "PASSED",
        "evidence_artifact_id": data["register"]("EVIDENCE", sha),
        "attested_scope_hash": bound["evidence_scope_hashes"]["read"],
        "comment": "Reviewed guide",
    }
    assert api("POST", path + "/manual-evidence", evidence).status_code == 403
    assert (
        api(
            "POST", path + "/manual-evidence", evidence | {"attested_scope_hash": "f" * 64}, reviewer=True
        ).status_code
        == 409
    )
    original = ok(api("POST", path + "/manual-evidence", evidence, reviewer=True))
    assert api("GET", path + "/stamp").status_code == 409
    scan(api, evidence["evidence_artifact_id"])
    stamp = ok(api("GET", path + "/stamp"))
    assert stamp["evidence_kinds"] == ["MANUAL"] and not stamp["check_environment_records"]
    review = ok(
        api("POST", "/reviews", {"task_node_id": "docs", "verification_id": stamp["verification_id"]}), 201
    )
    ok(api("POST", f"/reviews/{review['review_id']}/decision", {"decision": "APPROVE"}, reviewer=True))
    new_target, new_sha = "d" * 40, "e" * 40
    new_run = ok(
        api(
            "POST",
            "/verification-runs",
            req | {"revalidate_review_id": review["review_id"], "expected_target_head_sha": new_target},
        ),
        202,
    )
    from crewloom_core.contracts.shared_schemas import canonical_hash

    data["grant_run"](new_run["run_id"])
    impact = {
        "repository_id": req["repository_id"],
        "target_branch": req["target_branch"],
        "source_commit_sha": req["source_commit_sha"],
        "previous_target_head_sha": req["expected_target_head_sha"],
        "current_target_head_sha": new_target,
        "candidate_commit_sha": new_sha,
        "target_is_descendant": True,
        "conflict_resolved": False,
        "changed_paths": ["docs/guide.md"],
        "target_changed_paths": ["other.md"],
        "impacted_paths": ["docs/guide.md"],
        "analyzed_relations": [],
        "analysis_scope": "FULL_DEPENDENCY_GRAPH",
        "uncovered_paths": [],
        "analyzer_source": "adapter",
    }
    impact["evidence_hash"] = canonical_hash(impact)
    attestation.update(
        candidate_commit_sha=new_sha,
        expected_target_head_sha=new_target,
        impact_evidence_hash=impact["evidence_hash"],
        project_wide_build_config_dependency_files_changed=False,
    )
    new_binding = binding | {
        "candidate_commit_sha": new_sha,
        "candidate_artifact_id": data["register"]("CANDIDATE", new_sha),
        "classification_evidence_id": data["register"]("EVIDENCE", new_sha, attestation),
        "impact_evidence": impact,
        "target_changed_paths": impact["target_changed_paths"],
    }
    latest = ok(
        api(
            "POST",
            f"/verification-runs/{new_run['run_id']}/bind-candidate",
            new_binding,
            headers=service_headers("binder"),
        )
    )
    if scope == "CANDIDATE":
        assert latest["status"] == "WAITING_EVIDENCE"
        assert original["attested_scope_hash"] != latest["evidence_scope_hashes"]["read"]
        assert api("GET", f"/verification-runs/{latest['run_id']}/stamp").status_code == 409
        return
    assert latest["status"] == "COMPLETED"
    assert original["attested_scope_hash"] == latest["evidence_scope_hashes"]["read"]
    import psycopg

    with psycopg.connect(database_url) as db:
        reused = db.execute(
            "SELECT actor_user_id,recorded_at,reused_from_evidence_id FROM core.manual_evidence WHERE run_id=%s",
            (latest["run_id"],),
        ).fetchone()
    assert reused[0] == original["actor_user_id"]
    assert reused[1] == datetime.fromisoformat(original["recorded_at"])
    assert str(reused[2]) == original["evidence_id"]


def test_start_and_prestart_failure_serialize(api, run_setup):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    data = run_setup
    barrier = Barrier(2)
    now = datetime.now(UTC).isoformat()
    sha = data["binding"]["candidate_commit_sha"]

    def post(start):
        barrier.wait()
        if start:
            return api(
                "POST",
                data["path"] + "/start",
                {"runner_principal": "control", "candidate_commit_sha": sha, "started_at": now},
                headers=service_headers("control"),
            )
        return api(
            "PUT",
            data["path"] + "/result",
            {
                "run_id": data["run"]["run_id"],
                "candidate_commit_sha": sha,
                "executed": False,
                "failure_reason": "PRE_START_FAILURE",
                "completed_at": now,
            },
            headers=service_headers("control"),
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(post, [True, False]))
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert next(r for r in responses if r.status_code == 409).json()["error_code"] == "REVISION_CONFLICT"


def test_runner_identity_and_late_cancelled_result(api, run_setup, monkeypatch):
    data = run_setup
    grants = data["grants"] | {"other": data["grants"]["control"] | {"key": "test-other"}}
    configure_grants(monkeypatch, grants)
    path = data["path"]
    sha = data["binding"]["candidate_commit_sha"]
    now = datetime.now(UTC).isoformat()
    start = {"runner_principal": "control", "candidate_commit_sha": sha, "started_at": now}
    assert api("GET", path + "/runner-assignment", headers=service_headers("other")).status_code == 403
    assert api("POST", path + "/start", start, headers=service_headers("other")).status_code == 403
    assert api("POST", path + "/start", start).status_code == 403
    assert ok(api("POST", path + "/cancel", {"reason": "Cancelled"}))["status"] == "CANCELLED"
    result = {
        "run_id": data["run"]["run_id"],
        "candidate_commit_sha": sha,
        "executed": False,
        "failure_reason": "PRE_START_FAILURE",
        "completed_at": now,
    }
    assert (
        ok(api("PUT", path + "/result", result, headers=service_headers("control")))["status"] == "CANCELLED"
    )
    assert api("GET", path + "/stamp").status_code == 409


def test_allocation_limits_run_services_and_replay(api, run_setup, monkeypatch):
    data = run_setup
    original = data["run"]["run_id"]
    run = ok(api("POST", "/verification-runs", data["request"]), 202)
    run_id = run["run_id"]
    path = "/verification-runs/" + run_id
    candidate = data["binding"]["candidate_commit_sha"]
    now = datetime.now(UTC).isoformat()
    start = {"runner_principal": "control", "candidate_commit_sha": candidate, "started_at": now}
    result = {
        "run_id": run_id,
        "candidate_commit_sha": candidate,
        "executed": False,
        "failure_reason": "PRE_START_FAILURE",
        "completed_at": now,
    }
    actions = [
        ("POST", "/bind-candidate", data["binding"], "binder"),
        ("POST", "/runner-assignment", {"runner_principal": "control"}, "coord"),
        ("GET", "/runner-assignment", None, "coord"),
        ("GET", "/runner-assignment", None, "control"),
        ("POST", "/start", start, "control"),
        ("PUT", "/result", result, "control"),
        ("POST", "/cancel", {"reason": "Cancelled"}, "coord"),
    ]
    for method, suffix, body, name in actions:
        assert api(method, path + suffix, body, headers=service_headers(name)).status_code == 403
    grants = {
        k: v | {"resource_ids": [original, run_id] if k != "control" else [original]}
        for k, v in data["grants"].items()
    }
    configure_grants(monkeypatch, grants)
    ok(
        api(
            "POST", path + "/bind-candidate", data["binding"], headers=service_headers("binder", "bind-grant")
        )
    )
    assign = {"runner_principal": "control"}
    assert (
        api("POST", path + "/runner-assignment", assign, headers=service_headers("coord")).status_code == 403
    )
    grants["binder"]["resource_ids"] = [original]
    configure_grants(monkeypatch, grants)
    replay = api(
        "POST", path + "/bind-candidate", data["binding"], headers=service_headers("binder", "bind-grant")
    )
    assert replay.status_code == 403
    grants["control"]["resource_ids"].append(run_id)
    configure_grants(monkeypatch, grants)
    ok(api("POST", path + "/runner-assignment", assign, headers=service_headers("coord", "assigned")))
    grants["control"]["resource_ids"].remove(run_id)
    configure_grants(monkeypatch, grants)
    assert (
        api(
            "POST", path + "/runner-assignment", assign, headers=service_headers("coord", "assigned")
        ).status_code
        == 403
    )
