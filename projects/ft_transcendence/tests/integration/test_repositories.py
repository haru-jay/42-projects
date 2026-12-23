from uuid import uuid4

import psycopg
import pytest
from . import service_scopes


def service(key, request_key=None):
    return {"X-Internal-Service-Key": key, "X-Request-Id": str(uuid4()),
            "Idempotency-Key": request_key or str(uuid4())}


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


@pytest.fixture
def repo_request(monkeypatch, pool_id):
    repository_id = str(uuid4())
    monkeypatch.setenv("CORE_SERVICE_KEY_REPOSITORY_ADAPTER", "test-adapter")
    monkeypatch.setenv("CORE_SERVICE_KEY_WORKER", "test-worker")
    service_scopes.assign(pool_id, "repository-adapter", "worker")
    return {"repository_id": repository_id, "connector_id": "git-adapter",
            "default_branch": "main", "remote_reference": "org/project", "credential_reference": "vault-ref-01"}


def test_admin_registration_member_metadata_and_scoped_connection(
        client, pool_id, actor_headers, sync_headers, repo_request, monkeypatch):
    base = f"/internal/v1/pools/{pool_id}"
    repos = base + "/repositories"
    owner = actor_headers()
    guest = actor_headers("guest", "GUEST")
    ok(client.post(base + "/actors/sync", headers=sync_headers(), json={"membership_revision": 1,
        "actor": {"user_id": "guest", "display_name": "손님", "role": "GUEST"}}))
    assert client.post(repos, headers=guest, json=repo_request).status_code == 403
    created = ok(client.post(repos, headers=owner, json=repo_request), 201)
    assert created["capabilities"] == [] and created["state"] == "CONNECTING"
    assert created == ok(client.post(repos, headers=owner, json=repo_request), 201)
    detail = repos + "/" + created["repository_id"]
    assert created == ok(client.get(detail, headers=guest))
    assert "credential_reference" not in created and "remote_reference" not in created
    assert ok(client.get(repos + "?status=CONNECTING", headers=guest))["items"] == [created]
    assert ok(client.get(repos + "?status=READY", headers=guest))["items"] == []
    assert client.get(detail + "/connection", headers=owner).status_code == 403
    assert client.get(detail + "/connection", headers=service("test-worker") | {
        "X-Actor-User-Id": "member-1"}).status_code == 403
    assert ok(client.get(detail + "/connection", headers=service("test-adapter")))["object_format"] is None
    assert client.patch(detail + "/access", json={"credential_reference": "vault-v2"}, headers=guest).status_code == 403
    ok(client.patch(detail + "/access", json={"credential_reference": "vault-v2"}, headers=owner))
    assert ok(client.get(detail + "/connection", headers=service("test-worker")))["credential_reference"] == "vault-v2"
    service_scopes.revoke(pool_id, "worker")
    assert client.get(detail + "/connection", headers=service("test-worker")).status_code == 403


def test_registration_conflict_is_scoped(client, pool_id, pool_body, provisioning_headers, actor_headers, repo_request):
    base = f"/internal/v1/pools/{pool_id}/repositories"
    ok(client.post(base, headers=actor_headers(), json=repo_request), 201)
    assert client.post(base, headers=actor_headers(), json=repo_request).status_code == 409
    another = ok(client.post("/internal/v1/pools",
        headers={**provisioning_headers, "Idempotency-Key": "second-project"},
        json={**pool_body, "project_id": "other"}), 201)
    other = f"/internal/v1/pools/{another['pool_id']}/repositories"
    detail = other + "/" + repo_request["repository_id"]
    assert ok(client.get(other, headers=actor_headers()))["items"] == []
    assert client.get(detail, headers=actor_headers()).status_code == 404
    assert client.post(other, headers=actor_headers(), json=repo_request).status_code == 404
    assert client.get(detail + "/connection", headers=service("test-adapter")).status_code == 403
    service_scopes.assign(another["pool_id"], "repository-adapter")
    assert client.get(detail + "/connection", headers=service("test-adapter")).status_code == 404


def test_probe_pins_initial_expectation_across_failed_retries(
        client, pool_id, actor_headers, repo_request, database_url, monkeypatch):
    repos = f"/internal/v1/pools/{pool_id}/repositories"
    ok(client.post(repos, headers=actor_headers(), json=repo_request | {"initial_probe_requires_head": True}), 201)
    detail = repos + "/" + repo_request["repository_id"]
    url = detail + "/probe-result"
    target, wrong = "a" * 64, "b" * 64
    report = {"state": "READY", "object_format": "sha256", "capabilities": ["SNAPSHOT"], "observed_head_sha": wrong}
    assert client.post(url, headers=service("test-worker"), json=report).status_code == 403
    assert client.post(url, headers=actor_headers(), json=report).status_code == 403
    assert ok(client.post(url, headers=service("test-adapter"), json=report), 409)["error_code"] == "PROBE_HEAD_MISMATCH"
    key = service("test-adapter")
    mismatch = report | {"expected_initial_head_sha": target}
    assert ok(client.post(url, headers=key, json=mismatch), 409)["error_code"] == "PROBE_HEAD_MISMATCH"
    assert ok(client.post(url, headers=service("test-adapter"), json=report | {
        "expected_initial_head_sha": wrong}), 409)["error_code"] == "PROBE_HEAD_MISMATCH"
    assert ok(client.get(detail, headers=actor_headers()))["state"] == "CONNECTING"
    with psycopg.connect(database_url) as db:
        assert db.execute("""
            SELECT object_format, initial_expected_head_sha, last_observed_head_sha FROM core.repositories
            WHERE pool_id=%s AND repository_id=%s
        """, (pool_id, repo_request["repository_id"])).fetchone() == (None, target, wrong)
    ready = ok(client.post(url, headers=service("test-adapter"),
        json=mismatch | {"observed_head_sha": target}))
    assert ready["state"] == "READY" and ready["capabilities"] == ["SNAPSHOT"]
    assert ok(client.post(url, headers=service("test-adapter"), json=report))["state"] == "READY"
    assert ok(client.post(url, headers=key, json=mismatch), 409)["error_code"] == "PROBE_HEAD_MISMATCH"
    assert ok(client.get(detail + "/connection", headers=service("test-adapter")))["object_format"] == "sha256"
    service_scopes.revoke(pool_id, "repository-adapter")
    assert client.post(url, headers=key, json=mismatch).status_code == 403


def test_adapter_errors_and_secret_inputs_stay_out_of_metadata(
        client, pool_id, actor_headers, repo_request, database_url):
    repos = f"/internal/v1/pools/{pool_id}/repositories"
    secret = "sensitive-test-value"
    unsafe = "https://user:" + secret + "@example.invalid/repository"
    failed = client.post(repos, headers=actor_headers(), json=repo_request | {"remote_reference": unsafe})
    assert failed.status_code == 422 and secret not in failed.text
    ok(client.post(repos, headers=actor_headers(), json=repo_request), 201)
    detail = repos + "/" + repo_request["repository_id"]
    assert client.patch(detail + "/access", headers=actor_headers(), json={
        "credential_reference": "Bearer " + secret}).status_code == 422
    assert client.patch(detail + "/access", headers=actor_headers(), json={
        "credential_reference": "sk-" + "z" * 25}).status_code == 422
    result = ok(client.post(detail + "/probe-result", headers=service("test-adapter"), json={
        "object_format": "sha1", "state": "ERROR", "error": "Credential denied: " + secret,
        "capabilities": ["SNAPSHOT"]}))
    assert result["state"] == "ERROR" and result["capabilities"] == [] and secret not in str(result)
    assert secret not in client.get(detail, headers=actor_headers()).text
    with psycopg.connect(database_url) as db:
        assert secret not in db.execute("SELECT last_error FROM core.repositories WHERE repository_id=%s",
                                         (repo_request["repository_id"],)).fetchone()[0]


def test_rotation_revokes_capabilities_and_failed_initial_connection_keeps_head_gate(
        client, pool_id, actor_headers, repo_request, database_url):
    repos = f"/internal/v1/pools/{pool_id}/repositories"
    ok(client.post(repos, headers=actor_headers(), json=repo_request | {"initial_probe_requires_head": True}), 201)
    detail = repos + "/" + repo_request["repository_id"]
    probe = detail + "/probe-result"
    url = detail + "/access"
    error = {"object_format": "sha1", "state": "ERROR", "capabilities": [], "error": "No access"}
    assert ok(client.post(probe, headers=service("test-adapter"), json=error))["state"] == "ERROR"
    head = "a" * 40
    assert ok(client.post(probe, headers=service("test-adapter"), json=error | {
        "expected_initial_head_sha": head}))["state"] == "ERROR"
    rotated = ok(client.patch(url, headers=actor_headers(), json={"credential_reference": "vault-v2"}))
    assert rotated["state"] == "CONNECTING" and rotated["last_error"] is None
    valid = {"object_format": "sha1", "state": "READY", "capabilities": ["SNAPSHOT"],
             "expected_initial_head_sha": head, "observed_head_sha": head}
    changed = "b" * 40
    assert ok(client.post(probe, headers=service("test-adapter"), json=valid | {
        "expected_initial_head_sha": changed, "observed_head_sha": changed}), 409)["error_code"] == "PROBE_HEAD_MISMATCH"
    previous_probe = service("test-adapter")
    ready = ok(client.post(probe, headers=previous_probe, json=valid))
    assert ok(client.patch(url, headers=actor_headers(), json={"credential_reference": "vault-v2"})) == ready
    rotated = ok(client.patch(url, headers=actor_headers(), json={"credential_reference": "vault-v3"}))
    assert rotated["state"] == "CONNECTING" and rotated["capabilities"] == []
    assert ok(client.post(probe, headers=previous_probe, json=valid)) == ready
    assert ok(client.get(detail, headers=actor_headers()))["state"] == "CONNECTING"
    assert ok(client.post(probe, headers=service("test-adapter"), json=valid | {
        "expected_initial_head_sha": None, "observed_head_sha": changed}))["state"] == "READY"
    with psycopg.connect(database_url) as db:
        db.execute("UPDATE core.repositories SET state='ARCHIVED' WHERE pool_id=%s AND repository_id=%s",
                   (pool_id, repo_request["repository_id"]))
    assert client.patch(url, headers=actor_headers(), json={"credential_reference": "vault-v4"}).status_code == 409
    assert client.post(probe, headers=service("test-adapter"), json=valid).status_code == 409
    archived = ok(client.get(detail + "/connection", headers=service("test-adapter")))
    assert archived["state"] == "ARCHIVED" and archived["credential_reference"] == "vault-v3"
