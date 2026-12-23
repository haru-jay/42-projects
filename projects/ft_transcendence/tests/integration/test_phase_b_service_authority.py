import json
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from crewloom_core.api import app
from .phase_b import ok, service_headers
from . import service_scopes


def test_assignment_file_scopes_failures_and_recovers_after_restart(
    api, run_setup, pool_id, monkeypatch, tmp_path
):
    run_id, run_path = run_setup["run"]["run_id"], run_setup["path"]
    grants = {
        "integration-coordinator": {
            "key": "test-integration-coordinator", "pool_ids": [pool_id],
            "repository_ids": [run_setup["repo"]], "resource_ids": [run_id],
            "capabilities": ["execution-read", "run-coordinate", "event-consumer"],
        }
    }
    key = service_headers("integration-coordinator")
    service_scopes.assign(pool_id, "phase-b:integration-coordinator")
    monkeypatch.setenv("CORE_PHASE_B_CREDENTIALS", json.dumps(grants))
    monkeypatch.delenv("CORE_PHASE_B_ASSIGNMENTS_FILE", raising=False)
    assert api("GET", run_path, headers=key).status_code == 503

    path = tmp_path / "assignments.json"
    monkeypatch.setenv("CORE_PHASE_B_ASSIGNMENTS_FILE", str(path))
    for bad in (None, "{", '{"integration-coordinator":["invalid UUID"]}'):
        if bad is not None:
            path.write_text(bad, encoding="utf-8")
        assert api("GET", run_path, headers=key).status_code == 503
        ok(api("GET", "/events", headers=key))
        ok(api("GET", run_path))
        assert api("POST", run_path + "/bind-candidate", run_setup["binding"], headers=key).status_code == 403
    monkeypatch.setenv("CORE_PHASE_B_ASSIGNMENTS_FILE", str(tmp_path))
    assert api("GET", run_path, headers=key).status_code == 503
    ok(api("GET", "/events", headers=key))
    monkeypatch.setenv("CORE_PHASE_B_ASSIGNMENTS_FILE", str(path))
    path.write_text(json.dumps({"integration-coordinator": [run_id]}), encoding="utf-8")
    ok(api("GET", run_path, headers=key))
    with TestClient(app) as restarted:
        url = f"/internal/v1/pools/{pool_id}{run_path}"
        ok(restarted.get(url, headers=key))
        path.write_text("{}", encoding="utf-8")
        assert restarted.get(url, headers=key).status_code == 403
        path.unlink()
        assert restarted.get(url, headers=key).status_code == 503


def test_digest_capability_uses_only_its_allowed_pool(api, pool_id, tmp_path, monkeypatch):
    digest_path = "/test-suites/protected-environment-digests"
    service_scopes.assign(pool_id, "phase-b:image-cleanup")
    grant = {"key": "test-cleanup", "pool_ids": [pool_id], "capabilities": ["environment-digest-read"]}
    monkeypatch.setenv("CORE_PHASE_B_CREDENTIALS", json.dumps({"image-cleanup": grant}))
    monkeypatch.setenv("CORE_PHASE_B_ASSIGNMENTS_FILE", str(tmp_path / "missing.json"))
    monkeypatch.setenv("CORE_SERVICE_KEY_WORKER", "test-worker")
    monkeypatch.setenv("CORE_WORKER_ENVIRONMENT_DIGEST_POOL_IDS", json.dumps([pool_id]))
    assert api("GET", digest_path, headers=service_headers("worker")).status_code == 403
    assert ok(api("GET", digest_path, headers=service_headers("cleanup")))["items"] == []
    assert api("GET", "/events", headers=service_headers("cleanup")).status_code == 403
    service_scopes.revoke(pool_id, "phase-b:image-cleanup")
    assert api("GET", digest_path, headers=service_headers("cleanup")).status_code == 403


def prepare_payload(review):
    stamp = review["latest_candidate_stamp"]
    return {
        "review_id": review["review_id"], "verification_id": stamp["verification_id"],
        "expected_target_head_sha": stamp["expected_target_head_sha"],
    }


def test_execution_reader_uses_delegation_for_stamp_and_create(api, verified_run, pool_id, tmp_path, monkeypatch, actor_headers):
    run_id = verified_run["run"]["run_id"]
    grant = {"key": "test-adapter-reader", "capabilities": ["execution-read", "candidate-bind"],
             "pool_ids": [pool_id], "repository_ids": [verified_run["repo"]]}
    monkeypatch.setenv("CORE_PHASE_B_CREDENTIALS", json.dumps({"execution-adapter": grant}))
    service_scopes.assign(pool_id, "phase-b:execution-adapter")
    path = tmp_path / "assignments.json"
    monkeypatch.setenv("CORE_PHASE_B_ASSIGNMENTS_FILE", str(path))
    path.write_text(json.dumps({"execution-adapter": [run_id]}), encoding="utf-8")
    key = service_headers("adapter-reader")
    ok(api("GET", verified_run["path"], headers=key))
    assert api("GET", verified_run["path"] + "/stamp", headers=key).status_code == 403
    ok(api("GET", verified_run["path"] + "/stamp"))
    assert api("POST", "/verification-runs", verified_run["request"], headers=key).status_code == 403
    review = {"verification_id": verified_run["stamp"]["verification_id"], "task_node_id": "task"}
    assert api("POST", "/reviews", review, headers=key).status_code == 403
    session = actor_headers() | {"X-Internal-Service-Key": "test-session"}
    assert api("POST", "/reviews", review, headers=session).status_code == 403
    delegated = ok(api("POST", "/reviews", review), 201)
    assert api("GET", "/reviews", headers=session).status_code == 403
    assert api("GET", "/reviews/" + delegated["review_id"], headers=session).status_code == 403
    ok(api("GET", "/reviews/" + delegated["review_id"]))
    assert api("GET", "/reviews/" + delegated["review_id"], headers=key).status_code == 403


def test_prepare_binds_latest_approver_and_rechecks_a_replayed_request(api, approved_review):
    prepare = "/merge-operations/prepare"
    body = prepare_payload(approved_review)
    assert api("POST", prepare, body).status_code == 403  # The pool owner did not approve.
    ok(api("POST", prepare, body, reviewer=True, key="reserve"), 201)
    ok(api("POST", "/reviews/" + body["review_id"] + "/decision", {"decision": "REVOKE"}, reviewer=True))
    assert api("POST", prepare, body, reviewer=True, key="reserve").json()["error_code"] == "REAPPROVAL_REQUIRED"


def test_named_integration_services_require_the_assigned_review_and_original_writer(
    api, approved_review, pool_id, tmp_path, monkeypatch, verified_run
):
    body = prepare_payload(approved_review)
    review_id = body["review_id"]
    op = ok(api("POST", "/merge-operations/prepare", body, reviewer=True), 201)
    op_path = "/merge-operations/" + op["operation_id"]
    coordinator, adapter = "integration-coordinator", "execution-adapter"
    names = {
        coordinator: ["execution-read", "run-coordinate", "integration-read", "integration-write", "event-consumer"],
        adapter: ["execution-read", "candidate-bind", "integration-write", "recovery-evidence"],
    }
    grants = {
        name: {"key": "test-" + name, "capabilities": caps, "pool_ids": [pool_id],
               "repository_ids": [verified_run["repo"]]} for name, caps in names.items()
    }
    monkeypatch.setenv("CORE_PHASE_B_CREDENTIALS", json.dumps(grants))
    file = tmp_path / "reservations.json"
    service_scopes.assign(pool_id, "phase-b:integration-coordinator", "phase-b:execution-adapter")
    monkeypatch.setenv("CORE_PHASE_B_ASSIGNMENTS_FILE", str(file))
    file.write_text(json.dumps({coordinator: [review_id], adapter: [verified_run["run"]["run_id"]]}), encoding="utf-8")
    ok(api("GET", "/reviews/" + review_id, headers=service_headers(coordinator)))
    assert api("GET", "/reviews/" + str(uuid4()), headers=service_headers(coordinator)).status_code == 403
    assert api("POST", op_path + "/start", headers=service_headers(adapter)).status_code == 403
    file.write_text(json.dumps({coordinator: [review_id], adapter: [review_id]}), encoding="utf-8")
    ok(api("POST", op_path + "/start", headers=service_headers(adapter)))
    receipt = {field: op[field] for field in (
        "operation_id", "repository_id", "target_branch", "fence_token", "expected_target_head_sha", "candidate_commit_sha"
    )}
    receipt.update(writer_state="FENCED", operation_outcome="APPLIED", candidate_is_ancestor=False,
                   observed_target_head_sha=op["candidate_commit_sha"], observed_at="2026-11-01T00:00:00Z",
                   connector_receipt_id="writer-receipt")
    receipt["evidence_artifact_id"] = verified_run["register"]("EVIDENCE", op["candidate_commit_sha"], receipt)
    finalize = {"fence_token": op["fence_token"], "result": "COMMITTED", "executor_receipt_id": "writer-receipt",
                "observed_target_head_sha": op["candidate_commit_sha"], "receipt": receipt}
    assert api("POST", op_path + "/finalize", finalize, headers=service_headers(coordinator)).status_code == 403
    assert ok(api("POST", op_path + "/finalize", finalize, headers=service_headers(adapter)))["state"] == "COMMITTED"


@pytest.mark.parametrize("change", ["role", "decision"])
def test_prepare_waiting_on_pool_lock_observes_committed_change(
    api, approved_review, database_url, pool_id, sync_headers, change
):
    body = prepare_payload(approved_review)

    def wait_for_waiter(db, pid):
        deadline = monotonic() + 10
        while monotonic() < deadline:
            row = db.execute(
                "SELECT pid FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))", (pid,)
            ).fetchone()
            if row:
                return row[0]
            sleep(0.02)
        pytest.fail("Expected request to wait on the pool lock")

    with ThreadPoolExecutor(max_workers=2) as threads, psycopg.connect(database_url) as lock:
        lock.execute("SELECT pool_id FROM core.knowledge_pools WHERE pool_id=%s FOR UPDATE", (pool_id,))
        with psycopg.connect(database_url, autocommit=True) as observer:
            if change == "role":
                change_call = threads.submit(api, "POST", "/actors/sync", {
                    "membership_revision": 2, "actor": {"user_id": "reviewer", "display_name": "R", "role": "GUEST"}
                }, headers=sync_headers())
            else:
                change_call = threads.submit(api, "POST", "/reviews/" + body["review_id"] + "/decision",
                                             {"decision": "REVOKE"}, reviewer=True)
            first_waiter = wait_for_waiter(observer, lock.info.backend_pid)
            prepare_call = threads.submit(api, "POST", "/merge-operations/prepare", body, reviewer=True)
            wait_for_waiter(observer, first_waiter)
        lock.commit()
        ok(change_call.result())
        rejected = prepare_call.result()
        expected = (403, "ACTOR_CONTEXT_STALE") if change == "role" else (409, "REAPPROVAL_REQUIRED")
        assert (rejected.status_code, rejected.json()["error_code"]) == expected
        assert lock.execute("SELECT count(*) FROM core.merge_operations WHERE pool_id=%s", (pool_id,)).fetchone() == (0,)
