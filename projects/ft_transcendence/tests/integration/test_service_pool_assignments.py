import json
from uuid import uuid4

import psycopg

from .test_repositories import ok, service


def test_static_repository_list_does_not_grant_an_unassigned_project(
    client, pool_id, actor_headers, monkeypatch,
):
    repo_request = {"repository_id": str(uuid4()), "connector_id": "git", "default_branch": "main",
                    "remote_reference": "org/existing", "credential_reference": "ref"}
    monkeypatch.setenv("CORE_SERVICE_KEY_WORKER", "test-worker")
    monkeypatch.setenv("CORE_WORKER_REPOSITORY_IDS", json.dumps([repo_request["repository_id"]]))
    base = f"/internal/v1/pools/{pool_id}/repositories"
    ok(client.post(base, headers=actor_headers(), json=repo_request), 201)
    path = base + "/" + repo_request["repository_id"] + "/connection"
    assert client.get(path, headers=service("test-worker")).status_code == 403


def test_project_defaults_authorize_new_repository_and_revocation_survives_replay(
    client, pool_body, provisioning_headers, actor_headers, database_url, monkeypatch,
):
    monkeypatch.setenv("CORE_SERVICE_KEY_WORKER", "test-worker")
    monkeypatch.setenv("CORE_SERVICE_KEY_REPOSITORY_ADAPTER", "test-adapter")
    monkeypatch.setenv("CORE_PHASE_B_CREDENTIALS", json.dumps({
        "image-cleanup": {"key": "cleanup", "capabilities": ["environment-digest-read"]},
    }))
    with psycopg.connect(database_url) as db:
        for principal in ("worker", "repository-adapter", "phase-b:image-cleanup"):
            db.execute("INSERT INTO core.service_org_defaults(org_id, principal) VALUES (%s,%s)",
                       (pool_body["org_id"], principal))
    created = ok(client.post("/internal/v1/pools", headers=provisioning_headers, json=pool_body), 201)
    pool = created["pool_id"]
    base = f"/internal/v1/pools/{pool}"
    repo = str(uuid4())
    request = {"repository_id": repo, "connector_id": "git", "default_branch": "main",
               "remote_reference": "org/new", "credential_reference": "repo-ref"}
    ok(client.post(base + "/repositories", headers=actor_headers(), json=request), 201)
    detail = base + "/repositories/" + repo
    probe = {"state": "READY", "object_format": "sha1", "capabilities": ["SNAPSHOT"]}
    key = service("test-adapter")
    ok(client.post(detail + "/probe-result", headers=key, json=probe))
    assert ok(client.get(detail + "/connection", headers=service("test-worker")))["state"] == "READY"
    digest = base + "/test-suites/protected-environment-digests"
    ok(client.get(digest, headers=service("cleanup")))
    assert client.get(digest, headers=service("test-worker")).status_code == 403
    with psycopg.connect(database_url) as db:
        db.execute("DELETE FROM core.service_pool_assignments WHERE pool_id=%s", (pool,))
    ok(client.post("/internal/v1/pools", headers=provisioning_headers, json=pool_body), 201)
    assert client.post(detail + "/probe-result", headers=key, json=probe).status_code == 403
    assert client.get(detail + "/connection", headers=service("test-worker")).status_code == 403
    assert client.get(digest, headers=service("cleanup")).status_code == 403
