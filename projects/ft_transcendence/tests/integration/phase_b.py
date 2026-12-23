"""Build approved plans, verification evidence and reviews using the public HTTP contract."""

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
from . import service_scopes


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


@pytest.fixture
def api(client, pool_id, actor_headers, sync_headers):
    base = f"/internal/v1/pools/{pool_id}"
    ok(
        client.post(
            base + "/actors/sync",
            headers=sync_headers(),
            json={
                "membership_revision": 1,
                "actor": {"user_id": "reviewer", "display_name": "R", "role": "REVIEWER"},
            },
        )
    )

    def request(method, path, body=None, *, reviewer=False, key=None, headers=None):
        if headers is None:
            headers = actor_headers("reviewer", "REVIEWER", key=key) if reviewer else actor_headers(key=key)
        return client.request(method, base + path, headers=headers, json=body)

    return request


@pytest.fixture
def suite_definition(api, pool_id, monkeypatch):
    repo = str(uuid4())
    ok(
        api(
            "POST",
            "/repositories",
            {
                "repository_id": repo,
                "connector_id": "git",
                "default_branch": "develop",
                "remote_reference": "org/core",
                "credential_reference": "repo-key",
            },
        ),
        201,
    )
    monkeypatch.setenv("CORE_SERVICE_KEY_REPOSITORY_ADAPTER", "test-adapter")
    service_scopes.assign(pool_id, "repository-adapter")
    ok(
        api(
            "POST",
            f"/repositories/{repo}/probe-result",
            {
                "object_format": "sha1",
                "state": "READY",
                "capabilities": [
                    "SNAPSHOT",
                    "CANDIDATE_BUILD",
                    "VERIFICATION",
                    "REF_CAS",
                    "FENCE",
                    "RECONCILE",
                ],
            },
            headers={
                "X-Internal-Service-Key": "test-adapter",
                "X-Request-Id": "probe",
                "Idempotency-Key": "probe",
            },
        )
    )
    return {
        "repository_id": repo,
        "commit_sha": "a" * 40,
        "paths": ["tests"],
        "entrypoint": ["pytest", "-q"],
        "environment_digest": "a" * 64,
        "title": "Core checks",
    }


def seed_task(api, kind="CODE"):
    for node, content in [
        ("contract", {"acceptance_criteria": [{"criterion_id": "utf8", "description": "Export UTF-8"}]}),
        ("root", {"relations": [{"target_node_id": "contract", "relation_type": "REQUIRES_CONTRACT"}]}),
    ]:
        ok(
            api(
                "POST",
                "/nodes",
                {
                    "node_id": node,
                    "node_type": "CONTRACT",
                    "change_reason": "seed",
                    "content": {"title": node, "content_markdown": "", **content},
                },
            ),
            201,
        )
    ok(
        api(
            "POST",
            "/tasks",
            {"task_node_id": "task", "title": "Export", "description": "", "work_kind": kind},
        ),
        201,
    )


def approve_requirements(api, revision=1):
    ok(
        api(
            "PUT",
            "/tasks/task/requirements",
            {
                "expected_requirements_revision": revision,
                "state": "APPROVED",
                "binding_node_ids": ["root"],
                "reason": "Review requirements",
            },
        )
    )


def service_headers(name, key=None):
    return {
        "X-Internal-Service-Key": "test-" + name,
        "X-Request-Id": str(uuid4()),
        "Idempotency-Key": key or str(uuid4()),
    }


def configure_grants(monkeypatch, grants):
    credentials = {name: {"key": grant["key"], "capabilities": grant["capabilities"]}
                   for name, grant in grants.items()}
    for name, grant in grants.items():
        for pool_id in grant["pool_ids"]:
            service_scopes.assign(pool_id, f"phase-b:{name}")
    assignments = {name: grant.get("resource_ids", []) for name, grant in grants.items()}
    monkeypatch.setenv("CORE_PHASE_B_CREDENTIALS", json.dumps(credentials))
    Path(os.environ["CORE_PHASE_B_ASSIGNMENTS_FILE"]).write_text(json.dumps(assignments), encoding="utf-8")


@pytest.fixture
def run_setup(api, suite_definition, pool_id, pool_body, monkeypatch, tmp_path, request):
    monkeypatch.setenv("CORE_PHASE_B_ASSIGNMENTS_FILE", str(tmp_path / "active-assignments.json"))
    repo = suite_definition["repository_id"]
    seed_task(api)
    approve_requirements(api)
    suite = ok(api("POST", "/test-suites", suite_definition), 201)
    ok(
        api(
            "POST",
            f"/test-suites/{suite['suite_version_id']}/decision",
            {"decision": "APPROVE"},
            reviewer=True,
        )
    )
    plan = ok(
        api(
            "POST",
            "/verification-plans",
            dict(
                task_node_id="task",
                work_kind="CODE",
                reason="Run export tests",
                checks=[
                    dict(
                        check_id="auto",
                        evidence_kind="AUTOMATED",
                        suite_version_id=suite["suite_version_id"],
                        instruction="Run approved export checks",
                        node_id="contract",
                        criterion_id="utf8",
                    )
                ] + getattr(request, "param", []),
            ),
        ),
        201,
    )
    ok(api("POST", f"/verification-plans/{plan['plan_id']}/decision", {"decision": "APPROVE"}, reviewer=True))
    pack = ok(api("POST", "/context-packs/compile", dict(task_node_id="task", session_id="run-tests")), 201)
    grants = {
        name: dict(key="test-" + name, capabilities=[cap], pool_ids=[pool_id], repository_ids=[repo])
        for name, cap in [
            ("binder", "candidate-bind"),
            ("coord", "run-coordinate"),
            ("control", "runner-control"),
        ]
    }
    configure_grants(monkeypatch, grants)
    monkeypatch.setenv("CORE_SERVICE_KEY_WORKER", "test-artifact-worker")
    service_scopes.assign(pool_id, "worker:artifacts")
    blobs = {}

    def register(kind, sha, content=None):
        ident = str(uuid4())
        raw = json.dumps(content or {}).encode()
        blobs[ident] = raw
        ok(
            api(
                "POST",
                "/artifacts",
                dict(
                    artifact_id=ident,
                    storage_reference=f"raw/{pool_body['project_id']}/{ident}",
                    content_hash=hashlib.sha256(raw).hexdigest(),
                    kind=kind,
                    repository_id=repo,
                    commit_sha=sha,
                ),
                headers=service_headers("artifact-worker"),
            ),
            201,
        )
        return ident

    monkeypatch.setattr(
        "crewloom_core.artifact_service.exchange",
        lambda ctx, method, identifier, *args, **kwargs: blobs[identifier],
    )
    source = "a" * 40
    target = "b" * 40
    candidate = "c" * 40
    register("SOURCE", source)
    req = dict(
        task_node_id="task",
        context_pack_id=pack["pack_id"],
        plan_id=plan["plan_id"],
        repository_id=repo,
        review_base_commit_sha=target,
        source_commit_sha=source,
        target_branch="develop",
        expected_target_head_sha=target,
    )
    run = ok(api("POST", "/verification-runs", req), 202)

    def grant_run(run_id):
        for grant in grants.values():
            grant.setdefault("resource_ids", []).append(run_id)
        configure_grants(monkeypatch, grants)

    grant_run(run["run_id"])
    attestation = dict(
        source_commit_sha=source,
        expected_target_head_sha=target,
        candidate_commit_sha=candidate,
        changed_paths=["src/export.py"],
        classification="CODE",
        source_author_user_ids=["member-1"],
    )
    binding = dict(
        candidate_commit_sha=candidate,
        candidate_artifact_id=register("CANDIDATE", candidate),
        classification="CODE",
        changed_paths=attestation["changed_paths"],
        target_changed_paths=[],
        conflict_resolved=False,
        classification_evidence_id=register("EVIDENCE", candidate, attestation),
    )
    path = "/verification-runs/" + run["run_id"]
    ok(api("POST", path + "/bind-candidate", binding, headers=service_headers("binder")))
    ok(
        api(
            "POST",
            path + "/runner-assignment",
            dict(runner_principal="control"),
            headers=service_headers("coord"),
        )
    )
    return dict(
        run=run,
        repo=repo,
        suite=suite,
        plan=plan,
        binding=binding,
        request=req,
        path=path,
        register=register,
        headers=service_headers,
        grants=grants,
        grant_run=grant_run,
        attestation=attestation,
    )


def start_with_report(api, run_setup):
    data = run_setup
    run, path = data["run"], data["path"]
    sha = data["binding"]["candidate_commit_sha"]
    now = lambda: datetime.now(timezone.utc).isoformat()
    ok(
        api(
            "POST",
            path + "/start",
            dict(runner_principal="control", candidate_commit_sha=sha, started_at=now()),
            headers=service_headers("control"),
        )
    )
    result = dict(
        run_id=run["run_id"],
        candidate_commit_sha=sha,
        context_pack_id=run["request"]["context_pack_id"],
        binding_manifest_hash=run["binding_manifest_hash"],
        plan_hash=run["plan_hash"],
        executed=True,
        clean_checkout=True,
        exit_code=0,
        checks=[
            dict(check_id="auto", outcome="PASSED", evidence_artifact_id=data["register"]("EVIDENCE", sha))
        ],
        log_artifact_id=data["register"]("TEST_LOG", sha),
        completed_at=now(),
        check_environment_records=[
            dict(
                check_id="auto",
                test_suite_version=data["suite"]["suite_version_id"],
                environment_digest="a" * 64,
            )
        ],
    )
    return result


def scan(api, artifact_id):
    return ok(api("POST", "/redaction-scans", {"artifact_id": artifact_id},
                  headers=service_headers("artifact-worker")))


@pytest.fixture
def verified_run(api, run_setup):
    data, path = run_setup, run_setup["path"]
    result = start_with_report(api, data)
    scan(api, result["log_artifact_id"])
    scan(api, result["checks"][0]["evidence_artifact_id"])
    completed = ok(api("PUT", path + "/result", result, headers=service_headers("control")))
    assert completed["status"] == "COMPLETED"
    return data | dict(run=completed, stamp=ok(api("GET", path + "/stamp")))


def create_review(api, stamp):
    return ok(
        api(
            "POST",
            "/reviews",
            {"verification_id": stamp["verification_id"], "task_node_id": stamp["task_node_id"]},
        ),
        201,
    )


def approve_review(api, stamp):
    review = create_review(api, stamp)
    return ok(api("POST", f"/reviews/{review['review_id']}/decision", {"decision": "APPROVE"}, reviewer=True))


@pytest.fixture
def approved_review(api, verified_run):
    return approve_review(api, verified_run["stamp"])
