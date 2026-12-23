from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest

from crewloom_core.contracts.shared_schemas import ContextPackResponse, canonical_hash


@pytest.fixture
def api(client, pool_id, actor_headers):
    def call(method, path, body=None, *, key=None, actor=None, pool=pool_id):
        return client.request(
            method, f"/internal/v1/pools/{pool}{path}", json=body,
            headers=actor_headers(**(actor or {}), key=key),
        )

    return call


def task(api, task_id="TASK"):
    result = api("POST", "/tasks", {"task_node_id": task_id, "title": "테스트", "description": ""})
    assert result.status_code == 201, result.text


def node(api, node_id, node_type="CONTRACT", **content):
    result = api("POST", "/nodes", {
        "node_id": node_id, "node_type": node_type, "change_reason": "seed",
        "content": {"title": node_id, "content_markdown": "", **content},
    })
    assert result.status_code == 201, result.text


def revise(api, node_id, **changes):
    current = api("GET", f"/nodes/{node_id}").json()
    proposal = api("POST", "/proposals", {
        "target_node_id": node_id, "base_revision": current["revision"],
        "proposed_content": current["content"] | changes, "change_reason": "revise",
    })
    assert proposal.status_code == 201, proposal.text
    decision = api("POST", f"/proposals/{proposal.json()['proposal_id']}/decision",
                   {"decision": "APPROVE", "expected_current_revision": current["revision"]})
    assert decision.status_code == 200, decision.text


def requirements(api, ids, revision=1):
    result = api("PUT", "/tasks/TASK/requirements", {
        "expected_requirements_revision": revision, "binding_node_ids": ids,
        "state": "DRAFT", "reason": "set roots",
    })
    assert result.status_code == 200, result.text


def compile_body(session="web", **extra):
    return {"task_node_id": "TASK", "session_id": session, **extra}


def issue(api, session="web", **extra):
    result = api("POST", "/context-packs/compile", compile_body(session, **extra))
    assert result.status_code == 201, result.text
    ContextPackResponse.model_validate(result.json())
    return result.json()


def test_empty_pack_and_non_development_purposes(api, pool_id):
    task(api)
    body = compile_body()
    first = api("POST", "/context-packs/compile", body, key="web-open")
    assert first.status_code == 201, first.text
    pack = first.json()
    assert pack["locked_items"] == []
    assert (pack["requirements_revision"], pack["requirements_state"]) == (1, "DRAFT")
    assert pack["binding_manifest_hash"] == canonical_hash({
        "schema_version": 2, "pool_id": str(pool_id), "task_node_id": "TASK",
        "requirements_revision": 1, "bindings": [],
    })
    assert pack["content_hash"] == canonical_hash([])
    assert api("POST", "/context-packs/compile", body, key="web-open").json() == pack
    duplicate = api("POST", "/context-packs/compile", body)
    assert (duplicate.status_code, duplicate.json()["error_code"]) == (409, "REVISION_CONFLICT")
    for purpose, session in [("SUBMISSION", "web"), ("ANALYSIS", None)]:
        other = issue(api, session, pack_purpose=purpose)
        assert (other["pack_purpose"], other["session_id"]) == (purpose, session)
        assert other["pack_id"] != pack["pack_id"]
    restored = api("GET", "/context-packs/restore?task_node_id=TASK&session_id=web")
    assert restored.json() == pack
    assert api("GET", f"/context-packs/{pack['pack_id']}").json() == pack


def test_transitive_closure_manifest_and_redacted_content(api, pool_id):
    task(api)
    node(api, "참고", "ADR", contract_schema={"api_key": "fixture-value"})
    node(api, "C")
    node(api, "B", relations=[{"relation_type": "REQUIRES_CONTRACT", "target_node_id": "C"}])
    node(api, "Next", "USERFLOW")
    node(api, "A", "USERFLOW", flow_transitions={
        "next_branches": [{"condition": "ok", "target_uf_node_id": "Next", "contract_node_id": "B"}],
    })
    requirements(api, ["A", "C"])
    pack = issue(api, reference_node_ids=["참고", "C", "참고"])
    items = pack["locked_items"]
    assert [x["node_id"] for x in items] == ["A", "B", "C", "참고"]
    assert pack["binding_manifest_hash"] == canonical_hash({
        "schema_version": 2, "pool_id": str(pool_id), "task_node_id": "TASK",
        "requirements_revision": 2, "bindings": [
            {"node_id": node_id, "revision": 1} for node_id in ["A", "B", "C"]
        ],
    })
    assert pack["content_hash"] == canonical_hash(items)
    assert "fixture-value" not in str(pack)
    assert [x["binding"] for x in items] == [True, True, True, False]
    pack_path = f"/context-packs/{pack['pack_id']}"
    revise(api, "참고", content_markdown="new edition")
    status = api("GET", pack_path + "/status").json()
    assert status["binding_current"] and status["blocking_reasons"] == []
    assert status["reference_changes"] == [{"node_id": "참고", "revision": 2}]
    revise(api, "C", relations=[{"relation_type": "REQUIRES_CONTRACT", "target_node_id": "B"}])
    assert api("GET", pack_path).json() == pack
    status = api("GET", pack_path + "/status").json()
    assert status["binding_current"] is False
    assert status["reference_changes"] == [{"node_id": "참고", "revision": 2}]
    assert status["blocking_reasons"] == ["MANIFEST_CHANGED"]
    refreshed = api("POST", pack_path + "/refresh", {"session_id": "web"})
    assert refreshed.status_code == 201, refreshed.text
    assert refreshed.json()["binding_manifest_hash"] != pack["binding_manifest_hash"]


def test_quarantined_content_rolls_back_issuance_and_session_claim(api, database_url, pool_id):
    task(api)
    node(api, "confidential", content_markdown="-----BEGIN PRIVATE KEY-----\nfixture")
    path = "/context-packs/compile"
    body = compile_body(reference_node_ids=["confidential"])
    denied = api("POST", path, body, key="first")
    assert (denied.status_code, denied.json()["error_code"]) == (403, "SECRET_REVIEW_REQUIRED")
    assert "PRIVATE KEY" not in denied.text and "fixture" not in denied.text
    with psycopg.connect(database_url) as db:
        assert db.execute("SELECT count(*) FROM core.context_packs WHERE pool_id=%s", (pool_id,)).fetchone() == (0,)
    retry = api("POST", path, compile_body(), key="first")
    assert retry.status_code == 201, retry.text


def test_secret_identifiers_cannot_change_references_between_issue_and_replay(api):
    task(api)
    external_id = "ghp_" + "examplecredential"
    node(api, external_id, "ADR")
    node(api, "Spec", relations=[{"relation_type": "TARGETS", "target_node_id": external_id}])
    requirements(api, ["Spec"])
    response = api("POST", "/context-packs/compile", compile_body())
    assert (response.status_code, response.json().get("error_code")) == (403, "SECRET_REVIEW_REQUIRED")
    assert external_id not in response.text


def test_transition_race_replay_and_scoping(api):
    task(api)
    old = issue(api)["pack_id"]
    source = f"/context-packs/{old}/refresh"
    assert api("POST", source, {"session_id": "local"}).status_code == 404
    candidates = [api("POST", source, {"session_id": "web"}).json() for _ in range(2)]
    assert all(c["supersedes_pack_id"] == old for c in candidates)
    other = issue(api, "local")
    transition = {"task_node_id": "TASK", "session_id": "web", "expected_pack_id": old}
    assert api("POST", "/context-packs/confirm-transition", transition | {"pack_id": other["pack_id"]}).status_code == 404
    restore = "/context-packs/restore?task_node_id=TASK&session_id=web"
    assert api("GET", restore).json()["pack_id"] == old
    barrier = Barrier(2)

    def confirm(index):
        barrier.wait(timeout=10)
        return api("POST", "/context-packs/confirm-transition",
                   transition | {"pack_id": candidates[index]["pack_id"]}, key=f"confirm-{index}")

    with ThreadPoolExecutor(max_workers=2) as workers:
        responses = list(workers.map(confirm, range(2)))
    assert sorted(r.status_code for r in responses) == [200, 409]
    winner = next(i for i, r in enumerate(responses) if r.status_code == 200)
    assert responses[1 - winner].json()["error_code"] == "REVISION_CONFLICT"
    assert api("GET", restore).json() == candidates[winner]
    replay = api("POST", "/context-packs/confirm-transition",
                 transition | {"pack_id": candidates[winner]["pack_id"]}, key=f"confirm-{winner}")
    assert replay.json() == candidates[winner]


def test_pack_id_and_session_cannot_be_reused_across_pools(api, pool_body, provisioning_headers, client):
    task(api)
    node(api, "only-in-first", "ADR", content_markdown="first pool text")
    pack = issue(api, reference_node_ids=["only-in-first"])
    other = client.post("/internal/v1/pools", json=pool_body | {"project_id": str(uuid4())},
                        headers=provisioning_headers | {"Idempotency-Key": str(uuid4())})
    assert other.status_code == 201, other.text
    second = other.json()["pool_id"]
    task(lambda *args: api(*args, pool=second))
    path = f"/context-packs/{pack['pack_id']}"
    assert api("GET", path, pool=second).status_code == 404
    assert api("POST", path + "/refresh", {"session_id": "web"}, pool=second).status_code == 404
    body = compile_body(reference_node_ids=["only-in-first"])
    second_pack = api("POST", "/context-packs/compile", body, pool=second)
    assert second_pack.status_code == 201 and second_pack.json()["locked_items"] == []
    wrong_pool = api("POST", "/context-packs/confirm-transition", {
        "task_node_id": "TASK", "session_id": "web", "expected_pack_id": pack["pack_id"],
        "pack_id": second_pack.json()["pack_id"],
    })
    assert wrong_pool.status_code == 404


def test_current_holder_and_permissions_apply_to_reads_mutations_and_replays(
    api, client, pool_id, sync_headers
):
    task(api)
    node(api, "Required")
    node(api, "Notes", "ADR", content_markdown="private notes")
    node(api, "Root", "REQ", relations=[
        {"relation_type": "REQUIRES_CONTRACT", "target_node_id": "Required"},
        {"relation_type": "TARGETS", "target_node_id": "Notes"},
    ])
    requirements(api, ["Root"])
    actor = {"user": "reader", "role": "DEVELOPER"}
    member = {"display_name": "Reader", "user_id": "reader", "role": "DEVELOPER"}
    sync_path = f"/internal/v1/pools/{pool_id}/actors/sync"
    assert client.post(sync_path, headers=sync_headers(), json={"membership_revision": 1, "actor": member}).status_code == 200
    body = compile_body(reference_node_ids=["Notes"])
    first = api("POST", "/context-packs/compile", body, actor=actor, key="issue")
    assert first.status_code == 201, first.text
    original = first.json()
    old = original["pack_id"]
    old_path = f"/context-packs/{old}"
    new = api("POST", old_path + "/refresh", {"session_id": "web"}, actor=actor, key="refresh").json()["pack_id"]
    transition = {"task_node_id": "TASK", "session_id": "web", "expected_pack_id": old, "pack_id": new}
    assert api("POST", "/context-packs/confirm-transition", transition, actor=actor, key="confirm").status_code == 200
    restore = "/context-packs/restore?task_node_id=TASK&session_id=web"
    assert api("GET", old_path).status_code == 404  # Even the pool owner is a different holder.
    assert api("GET", restore).status_code == 404
    assert api("POST", old_path + "/refresh", {"session_id": "web"}).status_code == 404
    assert api("POST", "/context-packs/confirm-transition", transition).status_code == 404
    assert api("POST", "/context-packs/compile", compile_body(pack_purpose="SUBMISSION")).status_code == 404

    restrict = {"expected_min_role": "GUEST", "min_role": "ADMIN"}
    assert api("PATCH", "/nodes/Notes/access", restrict).status_code == 200
    for result in (
        api("GET", old_path, actor=actor), api("GET", restore, actor=actor),
        api("POST", "/context-packs/compile", body, actor=actor, key="issue"),
        api("POST", old_path + "/refresh", {"session_id": "web"}, actor=actor, key="refresh"),
        api("POST", "/context-packs/confirm-transition", transition, actor=actor, key="confirm"),
    ):
        assert result.status_code in (200, 201), result.text
        assert "Notes" not in result.text and "private notes" not in result.text
        view = result.json()
        assert view["binding_manifest_hash"] == original["binding_manifest_hash"]
        assert view["content_hash"] == canonical_hash(view["locked_items"])

    assert api("PATCH", "/nodes/Required/access", restrict).status_code == 200
    for result in (
        api("GET", old_path, actor=actor), api("GET", old_path + "/status", actor=actor), api("GET", restore, actor=actor),
        api("POST", "/context-packs/compile", body, actor=actor, key="issue"),
        api("POST", "/context-packs/compile", compile_body("different"), actor=actor),
        api("POST", old_path + "/refresh", {"session_id": "web"}, actor=actor, key="refresh"),
        api("POST", f"/context-packs/{new}/refresh", {"session_id": "web"}, actor=actor),
        api("POST", "/context-packs/confirm-transition", transition, actor=actor, key="confirm"),
    ):
        assert (result.status_code, result.json()["error_code"]) == (403, "REQUIRED_CONTEXT_FORBIDDEN")
        assert "Notes" not in result.text and "Root" not in result.text
    assert client.post(sync_path, headers=sync_headers(), json={
        "membership_revision": 2, "actor": member | {"is_active": False},
    }).status_code == 200
    inactive = api("GET", restore, actor=actor | {"revision": 2})
    assert (inactive.status_code, inactive.json()["error_code"]) == (403, "FORBIDDEN")


def test_pack_facts_are_sealed(api, database_url, pool_id):
    task(api)
    node(api, "extra")
    pack = issue(api)
    pack_id = pack["pack_id"]
    with psycopg.connect(database_url) as db:
        with pytest.raises(psycopg.errors.RaiseException), db.transaction():
            db.execute("UPDATE core.context_packs SET compiled_at=now() WHERE pack_id=%s", (pack_id,))
        with pytest.raises(psycopg.errors.RaiseException), db.transaction():
            db.execute("""
                INSERT INTO core.context_pack_items
                    (pool_id, task_node_id, pack_id, node_id, locked_revision, binding, inclusion_reason, snapshot)
                VALUES (%s, 'TASK', %s, 'extra', 1, false, 'REFERENCE', '{}'::jsonb)
            """, (pool_id, pack_id))
