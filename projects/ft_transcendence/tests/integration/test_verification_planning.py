import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest

from crewloom_core.contracts.shared_schemas import canonical_hash
from .phase_b import approve_requirements, ok, seed_task
from . import service_scopes


def test_suite_promotion_and_scoped_cleanup_pages(api, suite_definition, pool_id, monkeypatch):
    suites = "/test-suites"
    cleanup = suites + "/protected-environment-digests"
    worker = {"X-Internal-Service-Key": "test-cleanup", "X-Request-Id": "read-digests"}
    monkeypatch.setenv("CORE_SERVICE_KEY_WORKER", "test-worker")
    assert api("GET", cleanup, headers=worker | {"X-Internal-Service-Key": "test-worker"}).status_code == 403
    monkeypatch.setenv("CORE_PHASE_B_CREDENTIALS", json.dumps({
        "image-cleanup": {"key": "test-cleanup", "capabilities": ["environment-digest-read"], "pool_ids": [pool_id]}
    }))
    service_scopes.assign(pool_id, "phase-b:image-cleanup")
    assert api("GET", cleanup).status_code == 403
    assert ok(api("GET", cleanup, headers=worker))["items"] == []
    assert api("POST", suites, suite_definition | {"commit_sha": "b" * 64}).status_code == 422
    for digest in ["a", "a", "b", "c"]:
        definition = suite_definition | {"environment_digest": digest * 64}
        draft = ok(api("POST", suites, definition), 201)
        assert draft["state"] == "DRAFT" and draft["definition_hash"] == canonical_hash(definition)
        path = f"{suites}/{draft['suite_version_id']}/decision"
        if digest == "c":
            ok(api("POST", path, {"decision": "REJECT"}, reviewer=True))
            continue
        assert api("POST", path, {"decision": "APPROVE"}).status_code == 403
        approved = ok(api("POST", path, {"decision": "APPROVE"}, reviewer=True))
        assert approved["approved_by"] == "reviewer" and approved["approved_at"]
    assert len(ok(api("GET", suites + "?status=APPROVED"))["items"]) == 3
    first = ok(api("GET", cleanup + "?limit=1", headers=worker))
    assert first["items"] == ["a" * 64] and first["has_more"] and not first["page_complete"]
    next_page = cleanup + "?limit=1&cursor=" + first["next_cursor"]
    assert ok(api("GET", next_page, headers=worker)) == {
        "items": ["b" * 64], "has_more": False, "page_complete": True, "next_cursor": None,
    }
    path = suites + "/" + approved["suite_version_id"] + "/decision"
    assert ok(api("POST", path, {"decision": "REVOKE"}, reviewer=True))["state"] == "RETIRED"
    assert api("GET", next_page, headers=worker).status_code == 409
    assert ok(api("GET", cleanup, headers=worker))["items"] == ["a" * 64]
    assert api("POST", path, {"decision": "APPROVE"}, reviewer=True).status_code == 409






MANUAL = {"check_id": "manual", "evidence_kind": "MANUAL", "node_id": "contract", "criterion_id": "utf8",
          "instruction": "Read the exported document as UTF-8"}
PLANS = "/verification-plans"


def test_plan_approval_checks_live_closure_suites_and_manifest(api, suite_definition):
    seed_task(api)
    draft = {"task_node_id": "task", "work_kind": "CODE", "reason": "Check export"}
    empty = ok(api("POST", PLANS, draft), 201)
    assert {"REQUIREMENTS_DRAFT", "NO_CHECKS", "CODE_REQUIRES_AUTOMATED_CHECK"} <= set(empty["missing_requirements"])
    approve_requirements(api)
    assert "UNCOVERED_CRITERIA" in ok(api("GET", PLANS + "/" + empty["plan_id"]))["missing_requirements"]
    suite = ok(api("POST", "/test-suites", suite_definition), 201)
    suite_decision = f"/test-suites/{suite['suite_version_id']}/decision"
    auto = {"check_id": "auto", "evidence_kind": "AUTOMATED", "suite_version_id": suite["suite_version_id"],
            "instruction": "Run pinned suite"}
    plan = ok(api("POST", PLANS, draft | {"checks": [MANUAL, auto]}), 201)
    path = PLANS + "/" + plan["plan_id"]
    assert "SUITE_NOT_APPROVED" in plan["missing_requirements"]
    assert api("POST", path + "/decision", {"decision": "APPROVE"}, reviewer=True).status_code == 409
    ok(api("POST", suite_decision, {"decision": "APPROVE"}, reviewer=True))
    approved = ok(api("POST", path + "/decision", {"decision": "APPROVE"}, reviewer=True, key="approve"))
    pack = ok(api("POST", "/context-packs/compile", {"task_node_id": "task", "session_id": "manifest-check"}), 201)
    assert approved["state"] == "APPROVED" and approved["missing_requirements"] == []
    assert approved["approved_binding_manifest_hash"] == pack["binding_manifest_hash"]
    approve_requirements(api, revision=2)
    stale = ok(api("GET", path))
    assert "PLAN_APPROVED_FOR_DIFFERENT_MANIFEST" in stale["missing_requirements"]
    assert ok(api("POST", path + "/decision", {"decision": "APPROVE"}, reviewer=True, key="approve")) == approved
    renewed = ok(api("POST", path + "/decision", {"decision": "APPROVE"}, reviewer=True))
    assert renewed["approved_binding_manifest_hash"] != approved["approved_binding_manifest_hash"]
    next_plan = ok(api("POST", PLANS, draft | {"checks": [auto, MANUAL]}), 201)
    assert next_plan["plan_hash"] == plan["plan_hash"]
    ok(api("POST", PLANS + "/" + next_plan["plan_id"] + "/decision", {"decision": "APPROVE"}, reviewer=True))
    assert ok(api("GET", path))["state"] == "RETIRED"
    assert [p["plan_id"] for p in ok(api("GET", PLANS + "?task_node_id=task&status=APPROVED"))["items"]] == [next_plan["plan_id"]]
    ok(api("POST", suite_decision, {"decision": "REVOKE"}, reviewer=True))
    assert "SUITE_NOT_APPROVED" in ok(api("GET", PLANS + "/" + next_plan["plan_id"]))["missing_requirements"]


def test_document_plan_approval_and_current_read_permissions(api):
    seed_task(api, "DOCUMENTATION")
    approve_requirements(api)
    doc = {"task_node_id": "task", "work_kind": "DOCUMENTATION", "checks": [MANUAL], "reason": "Check the guide"}
    pending = ok(api("POST", PLANS, doc), 201)
    assert pending["missing_requirements"] == ["DOCUMENT_PATHS_REQUIRED"]
    definition = doc | {"document_path_allowlist": ["docs/**"]}
    draft = ok(api("POST", PLANS, definition, reviewer=True, key="doc"), 201)
    path = PLANS + "/" + draft["plan_id"]
    decided = ok(api("POST", path + "/decision", {"decision": "APPROVE"}, reviewer=True))
    assert decided["state"] == "APPROVED" and decided["missing_requirements"] == []
    assert api("POST", PLANS + "/" + pending["plan_id"] + "/decision", {"decision": "APPROVE"}).status_code == 409
    assert ok(api("GET", path))["state"] == "APPROVED"
    ok(api("PATCH", "/nodes/contract/access", {"expected_min_role": "GUEST", "min_role": "ADMIN"}))
    assert api("GET", path, reviewer=True).status_code in (403, 404)
    assert ok(api("GET", PLANS, reviewer=True))["items"] == []
    assert api("POST", PLANS, definition, reviewer=True, key="doc").status_code in (403, 404)


def test_concurrent_approval_keeps_one_pointer_and_seals_checks(api, database_url, pool_id):
    seed_task(api, "DOCUMENTATION")
    approve_requirements(api)
    definition = {"task_node_id": "task", "work_kind": "DOCUMENTATION", "checks": [MANUAL],
                  "reason": "Check guide", "document_path_allowlist": ["docs/**"]}
    ids = [ok(api("POST", PLANS, definition), 201)["plan_id"] for _ in range(2)]
    gate = Barrier(2)

    def approve(plan_id):
        gate.wait(timeout=10)
        return ok(api("POST", f"{PLANS}/{plan_id}/decision", {"decision": "APPROVE"}, reviewer=True))

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(approve, ids))
    assert all(p["state"] == "APPROVED" for p in results)
    rows = ok(api("GET", PLANS + "?task_node_id=task"))["items"]
    assert sorted(p["state"] for p in rows) == ["APPROVED", "RETIRED"]
    current = next(p["plan_id"] for p in rows if p["state"] == "APPROVED")
    with psycopg.connect(database_url) as db:
        assert str(db.execute("SELECT plan_id FROM core.task_approved_plans WHERE pool_id=%s", (pool_id,)).fetchone()[0]) == current
        with pytest.raises(psycopg.errors.RaiseException), db.transaction():
            db.execute("""
                INSERT INTO core.verification_plan_checks (pool_id, plan_id, check_id, evidence_kind, definition)
                VALUES (%s, %s, 'late', 'MANUAL', '{}')
            """, (pool_id, current))
        with pytest.raises(psycopg.errors.RaiseException), db.transaction():
            db.execute("UPDATE core.verification_plan_decisions SET comment='changed' WHERE plan_id=%s", (current,))
    first = ok(api("GET", PLANS + "?limit=1&task_node_id=task"))
    assert first["has_more"]
    assert api("GET", PLANS + "?limit=1&status=APPROVED&cursor=" + first["next_cursor"]).status_code == 409
    assert ok(api("POST", f"{PLANS}/{current}/decision", {"decision": "REVOKE"}))["state"] == "RETIRED"
    assert ok(api("GET", PLANS + "?status=APPROVED"))["items"] == []


def test_suite_submission_requires_a_path_and_an_executable(api, suite_definition):
    for invalid in [{"paths": ["  "]}, {"entrypoint": ["", "-q"]}]:
        response = api("POST", "/test-suites", suite_definition | invalid)
        assert (response.status_code, response.json().get("error_code")) == (422, "VALIDATION_ERROR")
    suite = ok(api("POST", "/test-suites", suite_definition | {"entrypoint": ["pytest", ""]}), 201)
    assert suite["definition"]["entrypoint"] == ["pytest", ""]


def test_code_task_requires_automated_evidence_even_if_draft_claims_documentation(api):
    seed_task(api)
    approve_requirements(api)
    definition = {"task_node_id": "task", "work_kind": "DOCUMENTATION", "document_path_allowlist": ["docs/**"],
                  "checks": [MANUAL | {"criterion_id": "other"}], "reason": "Review"}
    plan = ok(api("POST", PLANS, definition), 201)
    assert {"CODE_PLAN_REQUIRED", "UNCOVERED_CRITERIA", "UNKNOWN_CRITERIA"} <= set(plan["missing_requirements"])
    response = api("POST", f"{PLANS}/{plan['plan_id']}/decision", {"decision": "APPROVE"})
    assert (response.status_code, response.json()["error_code"]) == (409, "PLAN_NOT_READY")


def test_plan_cannot_use_another_pools_suite(api, suite_definition, client, pool_body, provisioning_headers, actor_headers):
    suite = ok(api("POST", "/test-suites", suite_definition), 201)
    foreign = ok(client.post("/internal/v1/pools", json=pool_body | {"project_id": str(uuid4())},
                             headers=provisioning_headers | {"Idempotency-Key": str(uuid4())}), 201)
    root = f"/internal/v1/pools/{foreign['pool_id']}"
    ok(client.post(root + "/tasks", json={"task_node_id": "task", "title": "Build", "description": ""},
                   headers=actor_headers()), 201)
    assert client.get(root + "/test-suites/" + suite["suite_version_id"], headers=actor_headers()).status_code == 404
    assert client.post(root + PLANS, json={"task_node_id": "task", "work_kind": "CODE", "reason": "Run",
        "checks": [{"check_id": "auto", "evidence_kind": "AUTOMATED", "instruction": "Run",
                    "suite_version_id": suite["suite_version_id"]}]}, headers=actor_headers()).status_code == 404
