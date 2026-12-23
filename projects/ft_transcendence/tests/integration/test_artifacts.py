from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from uuid import uuid4

import pytest
from . import service_scopes


@pytest.fixture
def pool_body(pool_body):
    return pool_body | {"project_id": str(uuid4())}


@pytest.fixture
def worker(pool_id, monkeypatch):
    service_scopes.assign(pool_id, "worker:artifacts")
    blobs, receipts = {}, []
    class Worker(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_GET(self):
            assert self.headers["X-Internal-Service-Key"] == "read-test"
            path = self.path.split("/")
            assert path[1:4] == ["artifact-service", "v1", "artifacts"] and path[5] == "content"
            raw = blobs.get(path[4])
            self.send_response(200 if raw is not None else 404)
            self.end_headers()
            if raw is not None:
                self.wfile.write(raw)
        def do_PUT(self):
            assert self.headers["X-Internal-Service-Key"] == "write-test"
            path = self.path.split("/")
            assert path[5] == "sanitized-content"
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            if self.headers["X-Source-Artifact-Id"] in rejected:
                self.send_response(409)
                self.end_headers()
                return
            digest = sha256(raw).hexdigest()
            assert self.headers["X-Content-Hash"] == digest
            blobs[path[4]] = raw
            receipt = dict(artifact_id=path[4], source_artifact_id=self.headers["X-Source-Artifact-Id"],
                           content_hash=digest, size_bytes=len(raw))
            receipts.append((self.headers["X-Project-Id"], receipt))
            self.send_response(201)
            self.end_headers()
            self.wfile.write(json.dumps(receipt).encode())
    rejected = set()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Worker)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("CORE_SERVICE_KEY_WORKER", "test-worker")
    monkeypatch.setenv("CORE_ARTIFACT_SERVICE_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("CORE_ARTIFACT_ACCESS_KEY", "read-test")
    monkeypatch.setenv("CORE_ARTIFACT_SANITIZED_WRITE_KEY", "write-test")
    try:
        yield blobs, receipts, rejected
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def worker_headers():
    return {"X-Internal-Service-Key": "test-worker", "X-Request-Id": str(uuid4()), "Idempotency-Key": str(uuid4())}


def register(client, base, worker, pool_body, raw, actor_headers):
    identifier = str(uuid4())
    worker[0][identifier] = raw
    value = {"artifact_id": identifier, "kind": "SOURCE", "content_hash": sha256(raw).hexdigest(),
             "storage_reference": f"raw/{pool_body['project_id']}/{identifier}"}
    assert client.post(base+"/artifacts", headers=actor_headers(), json=value).status_code == 403
    registered = client.post(base+"/artifacts", headers=worker_headers(), json=value)
    assert registered.status_code == 201, registered.text
    assert registered.json()["redaction_state"] == "PENDING"
    return identifier


def test_worker_project_revocation_blocks_artifact_and_receipt_replay(client, pool_id, pool_body, worker, monkeypatch):
    service_scopes.assign(pool_id, "worker")
    monkeypatch.setenv("CORE_WORKER_ARTIFACT_POOL_IDS", json.dumps([pool_id]))
    base = f"/internal/v1/pools/{pool_id}"
    artifact_id = str(uuid4())
    payload = {"artifact_id": artifact_id, "kind": "SOURCE", "content_hash": sha256(b"source").hexdigest(),
               "storage_reference": f"raw/{pool_body['project_id']}/{artifact_id}"}
    key = worker_headers()
    assert client.post(base + "/artifacts", headers=key, json=payload).status_code == 201
    receipt = base + "/idempotency-records/" + key["Idempotency-Key"]
    lookup = {"method": "POST", "canonical_path": base + "/artifacts"}
    assert client.get(receipt, headers=key, params=lookup).status_code == 200
    service_scopes.revoke(pool_id, "worker:artifacts")
    assert client.post(base + "/artifacts", headers=key, json=payload).status_code == 403
    assert client.get(receipt, headers=key, params=lookup).status_code == 404


def test_artifact_only_worker_can_upload_without_repository_access(client, pool_id, pool_body, actor_headers, worker):
    base = f"/internal/v1/pools/{pool_id}"
    repo = str(uuid4())
    registered = client.post(base + "/repositories", headers=actor_headers(), json={
        "repository_id": repo, "connector_id": "git", "default_branch": "main",
        "remote_reference": "org/project", "credential_reference": "ref",
    })
    assert registered.status_code == 201, registered.text
    register(client, base, worker, pool_body, b"source", actor_headers)
    assert client.get(base + f"/repositories/{repo}/connection", headers=worker_headers()).status_code == 403


def test_worker_receipt_and_current_document_access(client, pool_id, pool_body, worker, actor_headers):
    base = f"/internal/v1/pools/{pool_id}"
    raw = b"# Project\npassword=secret-for-test"
    identifier = register(client, base, worker, pool_body, raw, actor_headers)
    scan = lambda: client.post(base+"/redaction-scans", headers=worker_headers(), json={"artifact_id":identifier})
    first = scan()
    assert first.status_code == 200, first.text
    report = first.json()
    assert report["state"] == "REDACTED" and report["replacement_count"] >= 1
    assert worker[1][0][0] == pool_body["project_id"]
    assert b"secret-for-test" not in worker[0][report["sanitized_artifact_id"]]
    assert scan().json()["report_id"] == report["report_id"] and len(worker[1]) == 1
    imported = client.post(base+"/imports", headers=actor_headers(), json={
        "source_kind":"MARKDOWN", "source_reference":identifier,"source_revision":"1","requested_node_prefix":"DOC-"})
    assert imported.status_code == 202, imported.text
    proposal = client.get(base + "/proposals/" + imported.json()["proposal_ids"][0], headers=actor_headers())
    assert proposal.status_code == 200 and "secret-for-test" not in proposal.text
    detail = client.get(base + "/redaction-reports/" + report["report_id"], headers=actor_headers())
    assert detail.status_code == 200 and "secret-for-test" not in detail.text


def test_tampered_content_and_private_keys_are_never_imported(client, pool_id, pool_body, worker, actor_headers):
    base = f"/internal/v1/pools/{pool_id}"
    for raw in [b"original", b"-----BEGIN PRIVATE KEY-----\nsecret"]:
        identifier = register(client, base, worker, pool_body, raw, actor_headers)
        if raw == b"original":
            worker[0][identifier] = b"changed"
        result = client.post(base+"/redaction-scans", headers=worker_headers(), json={"artifact_id":identifier})
        assert result.status_code == 200 and result.json()["state"] == "QUARANTINED", result.text
    assert not worker[1]


def test_conflicting_worker_receipt_does_not_publish_copy(client, pool_id, pool_body, worker, actor_headers):
    base = f"/internal/v1/pools/{pool_id}"
    identifier = register(client, base, worker, pool_body, b"password=example", actor_headers)
    worker[2].add(identifier)
    result = client.post(base+"/redaction-scans", headers=worker_headers(), json={"artifact_id":identifier})
    assert (result.status_code, result.json()["error_code"], result.json()["retryable"]) == (409, "RESULT_CONFLICT", False)
    view = client.get(base+"/artifacts/"+identifier, headers=actor_headers()).json()
    assert view["redaction_state"] == "PENDING" and not worker[1]


@pytest.mark.parametrize("prior_mask", [False, True])
def test_replayed_scan_reassesses_a_superseded_report(client, pool_id, pool_body, worker, actor_headers, monkeypatch,
                                                      prior_mask):
    from crewloom_core.db import artifacts

    base = f"/internal/v1/pools/{pool_id}"
    identifier = register(client, base, worker, pool_body, b"Cookie: session=legacy-fixture\nlabel=old", actor_headers)
    headers = worker_headers()
    def scan():
        response = client.post(base + "/redaction-scans", headers=headers, json={"artifact_id": identifier})
        assert response.status_code == 200, response.text
        return response.json()

    with monkeypatch.context() as previous:
        previous.setattr(artifacts, "RULE_VERSION", "phase-a-1")
        previous.setattr(artifacts, "scan_text", lambda text: (
            (text.replace("label=old", "label=[REDACTED]"), {"fixture": 1}) if prior_mask else (text, {})
        ))
        first = scan()
    assert first["state"] == ("REDACTED" if prior_mask else "CLEAN")
    for artifact_id in filter(None, (identifier, first["sanitized_artifact_id"])):
        view = client.get(base + "/artifacts/" + artifact_id, headers=actor_headers())
        assert view.json()["redaction_state"] == "PENDING"
    current = scan()
    assert current["state"] == "REDACTED" and current["report_id"] != first["report_id"]
    assert b"legacy-fixture" not in worker[0][current["sanitized_artifact_id"]]
    assert scan()["report_id"] == current["report_id"] and len(worker[1]) == 1 + prior_mask
