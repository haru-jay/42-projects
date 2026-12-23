from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from importlib.resources import files
from . import service_scopes
from uuid import uuid4

import psycopg
import pytest

from crewloom_core.contracts.shared_schemas import canonical_hash


@pytest.fixture
def api(client, pool_id, actor_headers):
    def call(method, path, payload=None, *, pool=pool_id, actor=None, key=None):
        return client.request(method, f"/internal/v1/pools/{pool}{path}", json=payload,
                              headers=actor_headers(key=key, **(actor or {})))
    return call


def ok(result, status):
    assert result.status_code == status, result.text
    return result.json()


def content(title, body="", **extra):
    return {"title": title, "content_markdown": body, **extra}


def node(api, name, title=None, *, pool=None, kind="REQ", role="GUEST", body="", **extra):
    payload = {"node_id": name, "node_type": kind, "min_role": role, "change_reason": "initial spec",
               "content": content(title or name, body, **extra)}
    return ok(api("POST", "/nodes", payload, **({"pool": pool} if pool else {})), 201)


def suggest(api, name, text, *, revision=1, kind=None, **extra):
    payload = {"operation": "CREATE_NODE" if revision == 0 else "UPDATE_NODE",
               "target_node_id": name, "base_revision": revision, "proposed_content": content(text),
               "change_reason": "requested correction", "node_type": kind, **extra}
    return ok(api("POST", "/proposals", payload), 201)


def decision(api, pid, expected, **kwargs):
    return api("POST", f"/proposals/{pid}/decision", {"decision": "APPROVE", "expected_current_revision": expected},
               **kwargs)


def test_publication_race_and_immutable_history(api, database_url, pool_id):
    node(api, "N", "original")
    ids = [suggest(api, "N", title)["proposal_id"] for title in ("left", "right")]
    assert ok(api("GET", "/nodes/N"), 200)["content"]["title"] == "original"
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(lambda pid: decision(api, pid, 1, key="apply"), ids))
    assert sorted(r.status_code for r in results) == [200, 409]
    lost = next(r for r in results if r.status_code == 409)
    assert lost.json()["error_code"] == "REVISION_CONFLICT"
    winner = next(r.json() for r in results if r.status_code == 200)
    assert winner["status"] == "APPROVED" and winner["resulting_revision"] == 2
    assert decision(api, winner["proposal_id"], 1, key="apply").json() == winner
    history = ok(api("GET", "/nodes/N/revisions"), 200)["items"]
    assert [r["revision"] for r in history] == [2, 1]
    assert history[1]["changed_by"]["user_id"] == "member-1"
    assert history[1]["change_reason"] == "initial spec"
    assert ok(api("GET", "/nodes/N?revision=1"), 200)["content"]["title"] == "original"
    with psycopg.connect(database_url) as db, pytest.raises(psycopg.errors.RaiseException):
        db.execute("DELETE FROM core.node_revisions WHERE pool_id=%s AND node_id='N'", (pool_id,))


def test_source_and_target_visibility_search_and_replay(api, client, pool_id, sync_headers):
    guest = {"user": "reader", "role": "GUEST"}
    ok(client.post(f"/internal/v1/pools/{pool_id}/actors/sync", headers=sync_headers(), json={
        "membership_revision": 1, "actor": {"user_id": "reader", "display_name": "독자", "role": "GUEST"}
    }), 200)
    node(api, "S", "Private", role="ADMIN")
    node(api, "A", "가입", body="수락 조건",
         relations=[{"relation_type": "GOVERNS", "target_node_id": "S"}])
    node(api, "B", "가입 절차", body="약관 수락")
    prop = suggest(api, "A", "private draft", source_node_ids=["S"])
    assert prop["min_role"] == "ADMIN"
    pid = prop["proposal_id"]
    assert api("GET", f"/proposals/{pid}", actor=guest).status_code == 404
    assert ok(api("GET", "/proposals", actor=guest), 200)["items"] == []
    result = decision(api, pid, 1)
    assert (result.status_code, result.json()["error_code"]) == (409, "REAPPROVAL_REQUIRED")
    for path in ("/nodes/S", "/nodes/S?revision=1", "/nodes/S/revisions"):
        assert api("GET", path, actor=guest).status_code == 404
    for path in ("/nodes/A", "/nodes/A/revisions"):
        body = ok(api("GET", path, actor=guest), 200)
        item = body["items"][0] if "items" in body else body
        assert item["content"]["relations"] == []
    page = ok(api("GET", "/nodes?query=가입을%20수락&limit=1&sort_by=TITLE_ASC", actor=guest), 200)
    assert page["total_count"] == 2 and page["has_more"] and page["items"][0]["node_id"] == "A"
    path = "/nodes?query=가입을%20수락&limit=1&sort_by=TITLE_ASC&cursor=" + page["next_cursor"]
    assert ok(api("GET", path, actor=guest), 200)["items"][0]["node_id"] == "B"
    assert api("GET", path.replace("수락", "약관"), actor=guest).json()["error_code"] == "CURSOR_EXPIRED"
    ok(api("PATCH", "/nodes/A/access", {"expected_min_role": "GUEST", "min_role": "ADMIN"}), 200)
    assert api("GET", path, actor=guest).json()["error_code"] == "CURSOR_EXPIRED"
    assert decision(api, pid, 1).status_code == 200
    assert ok(api("GET", "/nodes", actor=guest), 200)["total_count"] == 1
    archive = {"expected_current_revision": 1, "reason": "retired"}
    saved = ok(api("POST", "/nodes/B/archive", archive, key="archive"), 200)
    assert saved["archived"]
    assert api("POST", "/nodes/B/archive", archive, key="archive").json() == saved
    assert api("GET", "/nodes/B", actor=guest).status_code == 404
    assert ok(api("GET", "/nodes?include_archived=true", actor=guest), 200)["total_count"] == 1


def test_create_task_through_proposal_is_initialized_once(api):
    p = suggest(api, "T", "task", revision=0, kind="TASK")
    assert api("GET", "/nodes/T").status_code == 404
    ok(decision(api, p["proposal_id"], 0), 200)
    task = ok(api("GET", "/tasks/T"), 200)
    assert task["lifecycle"] == "OPEN"
    requirements = ok(api("GET", "/tasks/T/requirements"), 200)
    assert requirements["state"] == "DRAFT" and requirements["binding_node_ids"] == []


def test_shared_import_approval_update_and_provenance(api, client, pool_body, provisioning_headers, database_url):
    source_pool = ok(client.post("/internal/v1/pools", headers=provisioning_headers | {"Idempotency-Key": "source"},
                                 json=pool_body | {"project_id": "source"}), 201)["pool_id"]
    source = node(api, "Org", "조직 문서", pool=source_pool, role="ADMIN")
    body = {"source_kind": "ORG_SHARED", "source_reference": source_pool + "/Org", "source_revision": "1",
            "requested_node_prefix": "Copy-"}
    received = ok(api("POST", "/imports", body, key="import"), 202)
    first = received["proposal_ids"][0]
    assert api("GET", "/nodes/Copy-Org").status_code == 404
    ok(decision(api, first, 0), 200)
    assert api("POST", "/imports", body, key="import").json() == received
    copy = ok(api("GET", "/nodes/Copy-Org"), 200)
    assert copy["min_role"] == "ADMIN"
    assert copy["shared_source"]["source_content_hash"] == canonical_hash(source["content"])
    assert copy["shared_source"]["source_available"]
    def source_api(method, path, payload=None, **kwargs):
        return api(method, path, payload, pool=source_pool, **kwargs)
    revision = suggest(source_api, "Org", "second")
    ok(decision(source_api, revision["proposal_id"], 1), 200)
    second = ok(api("POST", "/imports", body | {"source_revision": "2"}), 202)
    assert ok(api("GET", "/nodes/Copy-Org"), 200)["revision"] == 1
    ok(decision(api, second["proposal_ids"][0], 1), 200)
    assert ok(api("GET", "/nodes/Copy-Org"), 200)["shared_source"]["source_revision"] == 2
    with psycopg.connect(database_url) as db:
        db.execute("UPDATE core.actor_snapshots SET is_active=false WHERE pool_id=%s", (source_pool,))
    history = ok(api("GET", "/nodes/Copy-Org/revisions"), 200)["items"]
    assert [r["shared_source"]["source_revision"] for r in history] == [2, 1]
    assert all(not r["shared_source"]["source_available"] for r in history)
    assert api("GET", "/imports/" + received["import_id"]).status_code == 404


def test_repository_file_intake_reports_partial_conflicts_and_preserves_original(
        api, client, pool_id, pool_body, database_url, monkeypatch, actor_headers):
    repository_id = f"repo-{uuid4()}"
    ok(api("POST", "/repositories", {"repository_id": repository_id, "connector_id": "internal",
           "remote_reference": "example", "credential_reference": "ref", "default_branch": "main"}), 201)
    commit = "a" * 40
    base = f"/internal/v1/pools/{pool_id}"
    monkeypatch.setenv("CORE_SERVICE_KEY_REPOSITORY_ADAPTER", "test-adapter")
    service_scopes.assign(pool_id, "repository-adapter", "worker:artifacts")
    monkeypatch.setenv("CORE_SERVICE_KEY_WORKER", "test-worker")
    def service(key):
        return {"X-Internal-Service-Key": key, "X-Request-Id": str(uuid4()), "Idempotency-Key": str(uuid4())}
    ok(client.post(base + f"/repositories/{repository_id}/probe-result", headers=service("test-adapter"), json={
        "state": "READY", "capabilities": ["SNAPSHOT"], "object_format": "sha1", "observed_head_sha": commit
    }), 200)
    new, existing, wrong = (str(uuid4()) for _ in range(3))
    raw = b"# From artifact\n\nbody"
    for identifier, sha in [(new, commit), (existing, commit), (wrong, "b" * 40)]:
        ok(client.post(base + "/artifacts", headers=service("test-worker"), json={
            "artifact_id": identifier, "storage_reference": f"raw/{pool_body['project_id']}/{identifier}",
            "kind": "SOURCE", "repository_id": repository_id, "commit_sha": sha,
            "content_hash": sha256(raw).hexdigest()
        }), 201)
    # Only the external worker transport is substituted. Real scope, hash, scan
    # and document binding run in the ingestion transaction.
    monkeypatch.setattr("crewloom_core.artifact_service.exchange", lambda *args, **kwargs: raw)
    node(api, "Existing", "first")
    request = {"source_kind": "REPOSITORY", "source_reference": repository_id, "source_revision": "main",
               "requested_node_prefix": "Doc", "source_commit_sha": commit, "files": [
                   {"file_path": "new.md", "target_node_id": "New", "node_type": "TASK", "operation": "CREATE_NODE",
                    "content_artifact_id": new},
                   {"file_path": "existing.md", "target_node_id": "Existing", "operation": "UPDATE_NODE",
                    "base_revision": 1, "content_artifact_id": existing},
                   {"file_path": "stale.md", "target_node_id": "Existing", "operation": "UPDATE_NODE",
                    "base_revision": 9},
                   {"file_path": "wrong.md", "target_node_id": "Wrong", "node_type": "REQ",
                    "operation": "CREATE_NODE", "content_artifact_id": wrong},
               ]}
    received = ok(api("POST", "/imports", request, key="first"), 202)
    with psycopg.connect(database_url) as db:
        documents = db.execute("""
            SELECT artifact_id,node_id FROM core.artifact_documents WHERE artifact_id = ANY(%s)
        """, ([new, existing, wrong],)).fetchall()
        assert set(documents) == {(new, "New"), (existing, "Existing")}
    results = received["file_results"]
    assert [item["status"] for item in results] == ["PROPOSED", "PROPOSED", "CONFLICT", "ERROR"]
    assert results[3]["error_code"] == "NOT_FOUND"
    assert (results[2]["base_revision"], results[2]["observed_revision"]) == (9, 1)
    for item, revision in zip(results[:2], (0, 1)):
        ok(decision(api, item["proposal_id"], revision), 200)
    status_path = "/imports/" + received["import_id"]
    assert client.get(base + status_path, headers=service("test-worker")).status_code == 403
    assert client.get(base + status_path, headers=service("test-backend")).status_code == 401
    session = actor_headers() | {"X-Internal-Service-Key": "test-session"}
    assert client.get(base + status_path, headers=session).status_code == 403
    fetched = ok(api("GET", status_path), 200)
    assert [r["resulting_revision"] for r in fetched["file_results"]] == [1, 2, None, None]
    assert fetched["file_results"][2]["observed_revision"] == 1
    assert api("POST", "/imports", request, key="first").json() == received

    ok(api("PATCH", "/nodes/New/access", {"expected_min_role": "GUEST", "min_role": "ADMIN"}), 200)
    second = ok(api("POST", "/imports", request | {"files": [
        {"file_path": "again.md", "target_node_id": "PublicName", "node_type": "REQ",
         "operation": "CREATE_NODE", "content_artifact_id": new, "min_role": "GUEST"},
        {"file_path": "wrong-kind.md", "target_node_id": "Existing", "node_type": "TASK",
         "operation": "UPDATE_NODE", "base_revision": 2, "content_artifact_id": new},
    ]}), 202)
    assert [r["status"] for r in second["file_results"]] == ["PROPOSED", "ERROR"]
    protected = ok(api("GET", "/proposals/" + second["proposal_ids"][0]), 200)
    assert (protected["min_role"], protected["source_node_ids"]) == ("ADMIN", ["New"])
    with psycopg.connect(database_url) as db:
        assert not db.execute("""
            SELECT 1 FROM core.artifact_documents WHERE artifact_id=%s AND node_id='Existing'
        """, (new,)).fetchone()


def test_markdown_import_proposes_create_update_and_quarantine(api, monkeypatch):
    from crewloom_core.api.access import DomainError
    from crewloom_core.contracts.shared_schemas import ErrorCode

    monkeypatch.setattr("crewloom_core.db.knowledge._artifact_text", lambda ctx, ref, *, target_node_id: "# Imported\nbody")
    body = {"source_kind": "MARKDOWN", "source_reference": "artifact", "source_revision": "v1",
            "requested_node_prefix": "P-"}
    first = ok(api("POST", "/imports", body), 202)
    ok(decision(api, first["proposal_ids"][0], 0), 200)
    published = ok(api("GET", "/nodes/P-1"), 200)["content"]
    assert (published["title"], published["content_markdown"]) == ("Imported", "# Imported\nbody")
    second = ok(api("POST", "/imports", body | {"source_revision": "v2", "source_reference": "second-artifact"}), 202)
    ok(decision(api, second["proposal_ids"][0], 1), 200)
    assert ok(api("GET", "/nodes/P-1"), 200)["revision"] == 2

    node(api, "Collision-1")
    collision = api("POST", "/imports", body | {"requested_node_prefix": "Collision-"})
    assert (collision.status_code, collision.json()["error_code"]) == (409, "REVISION_CONFLICT")

    def quarantined(ctx, ref, *, target_node_id):
        raise DomainError(409, ErrorCode.SECRET_REVIEW_REQUIRED, "Quarantined")

    monkeypatch.setattr("crewloom_core.db.knowledge._artifact_text", quarantined)
    result = ok(api("POST", "/imports", body | {"source_reference": "blocked"}), 202)
    assert result["state"] == "QUARANTINED" and result["proposal_ids"] == []


def content_full(title, text):
    from crewloom_core.contracts.shared_schemas import KnowledgeContent
    return KnowledgeContent(title=title, content_markdown=text).model_dump(mode="json")


def test_automation_records_policy_decider_and_respects_contract_override(api, database_url, pool_id):
    ok(api("PUT", "/policy", {"expected_revision": 1, "policy": {
        "ai_spec_proposal": "AUTO", "module_contract_change": "NOTIFY_ONLY"
    }}), 200)
    applied = suggest(api, "N", "auto", revision=0, kind="REQ")
    assert applied["effective_policy_mode"] == "AUTO"
    assert (applied["status"], applied["resolved_by"], applied["effective_policy_revision"]) == (
        "APPROVED", "policy-applier", 2
    )
    with psycopg.connect(database_url) as db:
        assert db.execute("""
            SELECT created_by, approved_by FROM core.node_revisions WHERE pool_id=%s AND node_id='N'
        """, (pool_id,)).fetchone() == ("member-1", "policy-applier")
    notified = suggest(api, "C", "notify", revision=0, kind="CONTRACT")
    assert (notified["status"], notified["effective_policy_mode"]) == ("NOTIFIED", "NOTIFY_ONLY")
    assert api("GET", "/nodes/C").status_code == 404
    node(api, "S", role="OWNER")
    node(api, "Public")
    needs_acl = suggest(api, "Public", "source classified", source_node_ids=["S"])
    assert (needs_acl["status"], needs_acl["effective_policy_mode"]) == ("PENDING", "AUTO")
    assert ok(api("GET", "/nodes/Public"), 200)["revision"] == 1


def test_proposal_policy_is_frozen_across_decision_and_legacy_replay(api, database_url, pool_id):
    payload = {"operation": "CREATE_NODE", "target_node_id": "new", "node_type": "REQ",
               "base_revision": 0, "change_reason": "Requested", "proposed_content": content("new")}
    pending = ok(api("POST", "/proposals", payload, key="propose"), 201)
    pid = pending["proposal_id"]
    ok(api("PUT", "/policy", {"expected_revision": 1, "policy": {"ai_spec_proposal": "AUTO"}}), 200)
    approved = ok(decision(api, pid, 0, key="approve"), 200)
    assert (pending["status"], approved["status"]) == ("PENDING", "APPROVED")
    for proposal in (pending, approved, ok(api("GET", "/proposals/" + pid), 200),
                     ok(api("GET", "/proposals"), 200)["items"][0]):
        assert (proposal["effective_policy_mode"], proposal["effective_policy_revision"]) == (
            "APPROVAL_REQUIRED", 1
        )
    with psycopg.connect(database_url) as db:
        db.execute("""
            UPDATE core.idempotency_records SET response_body=response_body-'effective_policy_mode'
            WHERE scope_key=%s AND idempotency_key IN ('propose','approve')
        """, (pool_id,))
    assert ok(api("POST", "/proposals", payload, key="propose"), 201) == pending
    assert ok(decision(api, pid, 0, key="approve"), 200) == approved
    with psycopg.connect(database_url) as db, pytest.raises(psycopg.errors.RaiseException):
        db.execute("""
            UPDATE core.change_proposals SET effective_policy_revision=2, effective_policy_mode='AUTO'
            WHERE proposal_id=%s
        """, (pid,))


def test_proposal_policy_backfills_legacy_rows_by_node_type_and_recorded_revision(api, database_url, pool_id):
    node(api, "contract", kind="CONTRACT")
    ok(api("PUT", "/policy", {"expected_revision": 1, "policy": {
        "ai_spec_proposal": "AUTO", "module_contract_change": "NOTIFY_ONLY"
    }}), 200)
    suggest(api, "contract", "change")
    suggest(api, "spec", "auto", revision=0, kind="REQ")
    ok(api("PUT", "/policy", {"expected_revision": 2, "policy": {}}), 200)
    script = files("crewloom_core.db").joinpath("migrations/030_proposal_policy_mode.sql")
    with psycopg.connect(database_url) as db, db.transaction(force_rollback=True):
        db.execute("""
            CREATE TEMP TABLE change_proposals AS
            SELECT pool_id,target_node_id,effective_policy_revision,
                   CASE WHEN operation='CREATE_NODE' THEN node_type END AS node_type
            FROM core.change_proposals WHERE pool_id=%s
        """, (pool_id,))
        db.execute("SET LOCAL search_path TO pg_temp, core, pg_catalog")
        db.execute(script.read_text(encoding="utf-8"))
        assert db.execute("""
            SELECT target_node_id,effective_policy_revision,effective_policy_mode
            FROM change_proposals ORDER BY target_node_id
        """).fetchall() == [("contract", 2, "NOTIFY_ONLY"), ("spec", 2, "AUTO")]


def test_org_shared_never_binds_an_unrelated_local_id(api, client, pool_body, provisioning_headers):
    src = ok(client.post("/internal/v1/pools", headers=provisioning_headers | {"Idempotency-Key": "source"},
                         json=pool_body | {"project_id": "shared-library"}), 201)["pool_id"]
    node(api, "Contract", pool=src, kind="CONTRACT")
    node(api, "Flow", pool=src, relations=[{"relation_type": "REQUIRES_CONTRACT", "target_node_id": "Contract"}])
    node(api, "Contract", title="unrelated pool-local contract", kind="CONTRACT")
    body = {"source_kind": "ORG_SHARED", "source_revision": "1", "requested_node_prefix": "Copy-"}
    path = {"source_reference": src + "/Flow"}
    refused = api("POST", "/imports", body | path)
    assert (refused.status_code, refused.json()["error_code"]) == (409, "REAPPROVAL_REQUIRED")
    imported = ok(api("POST", "/imports", body | {"source_reference": src + "/Contract"}), 202)
    ok(decision(api, imported["proposal_ids"][0], 0), 200)
    flow = ok(api("POST", "/imports", body | path), 202)
    proposal = ok(api("GET", "/proposals/" + flow["proposal_ids"][0]), 200)
    assert proposal["proposed_content"]["relations"] == [
        {"relation_type": "REQUIRES_CONTRACT", "target_node_id": "Copy-Contract"}
    ]
    ok(decision(api, flow["proposal_ids"][0], 0), 200)
    shared = ok(api("GET", "/nodes/Copy-Flow"), 200)
    assert shared["content"]["relations"] == proposal["proposed_content"]["relations"]
