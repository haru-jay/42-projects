import psycopg
import pytest

from .phase_b import approve_requirements, ok, seed_task, service_headers
from .test_reviews import revalidate_candidate


PATH = "/tasks/task/change-relevance"


def guidance(node_id, revision=1):
    return {"change_kind": "REFERENCE_GUIDANCE", "knowledge_node_id": node_id, "knowledge_revision": revision}


def code(*files, before="a" * 40, after="b" * 40):
    return {"change_kind": "CODE_CHANGE", "from_commit_sha": before, "to_commit_sha": after,
            "changed_paths": [{"path": file, "status": "M"} if isinstance(file, str) else file for file in files]}


@pytest.fixture
def developer(api, client, pool_id, actor_headers, sync_headers):
    for user, role in [("dev", "DEVELOPER"), ("guest", "GUEST")]:
        ok(client.post(f"/internal/v1/pools/{pool_id}/actors/sync", headers=sync_headers(), json={
            "membership_revision": 1, "actor": {"user_id": user, "role": role, "display_name": user},
        }))
    return actor_headers("dev", "DEVELOPER") | {"X-Internal-Service-Key": "test-session"}


UNKNOWN = {"task_node_id": "task", "classification": "UNDETERMINED", "matched_node_ids": [], "reason_summary": None}


def test_guidance_uses_only_current_visible_task_binding_paths(api, developer):
    seed_task(api)
    approve_requirements(api)
    def classify(body):
        return ok(api("POST", PATH, body, headers=developer))

    direct = classify(guidance("root"))
    transitive = classify(guidance("contract"))
    assert (direct["classification"], direct["matched_node_ids"]) == ("REQUIRED_GUIDANCE", ["root"])
    assert (transitive["classification"], transitive["matched_node_ids"]) == ("REQUIRED_GUIDANCE", ["contract"])
    assert classify(guidance("contract", 999)) == classify(guidance("missing")) == UNKNOWN
    ok(api("POST", "/nodes", {"node_id": "private", "node_type": "ADR", "min_role": "ADMIN",
                              "change_reason": "seed", "content": {"title": "private", "content_markdown": ""}}), 201)
    ok(api("PUT", "/tasks/task/requirements", {"binding_node_ids": ["root", "private"], "state": "APPROVED",
                                                "expected_requirements_revision": 2, "reason": "add binding"}))
    assert classify(guidance("private")) == UNKNOWN
    assert classify(guidance("root")) == direct
    ok(api("PATCH", "/nodes/root/access", {"expected_min_role": "GUEST", "min_role": "ADMIN"}))
    assert classify(guidance("root")) == classify(guidance("contract")) == UNKNOWN
    ok(api("PATCH", "/nodes/task/access", {"expected_min_role": "GUEST", "min_role": "ADMIN"}))
    hidden = api("POST", PATH, guidance("contract"), headers=developer)
    missing = api("POST", "/tasks/missing/change-relevance", guidance("contract"), headers=developer)
    assert hidden.status_code == missing.status_code == 404
    assert hidden.json() == missing.json()


def test_reference_through_invisible_flow_destination_has_no_observable_match(api, developer):
    seed_task(api)
    for name, content, role in [
        ("private-flow", {}, "ADMIN"),
        ("entry", {"flow_transitions": {"next_branches": [
            {"condition": "private route", "target_uf_node_id": "private-flow", "contract_node_id": "contract"},
        ]}}, "GUEST"),
    ]:
        ok(api("POST", "/nodes", {"node_id": name, "node_type": "USERFLOW", "min_role": role,
                                  "change_reason": "seed", "content": {"title": name, "content_markdown": "", **content}}), 201)
    ok(api("PUT", "/tasks/task/requirements", {"binding_node_ids": ["entry"], "state": "APPROVED",
                                                "expected_requirements_revision": 1, "reason": "use flow"}))
    assert ok(api("POST", PATH, guidance("contract"), headers=developer)) == UNKNOWN


def test_code_requires_a_current_commit_scoped_visible_link(api, run_setup, developer):
    def classify(body):
        return ok(api("POST", PATH, body, headers=developer))

    matched = classify(code("tests/export.py"))
    assert (matched["classification"], matched["matched_node_ids"]) == ("CONTRACT_OR_BUILD", ["contract"])
    renamed = code({"path": "moved.py", "old_path": "tests/export.py", "status": "R"})
    assert classify(renamed) == matched
    assert classify(code({"path": "tests/export.py", "status": "D"})) == matched
    for insufficient in (code(), code("pyproject.toml"), code("tests-old/export.py"),
                         code("tests/export.py", before="d" * 40), code("tests/../export.py"),
                         code({"path": "tests/export.py", "status": "A"}),
                         code({"path": "moved.py", "old_path": "tests/export.py", "status": "C"}),
                         code({"path": "tests/export.py", "status": "R"}),
                         code("tests/export.py", "unknown")):
        assert classify(insufficient) == UNKNOWN
    ok(api("PATCH", "/nodes/contract/access", {"expected_min_role": "GUEST", "min_role": "ADMIN"}))
    assert classify(code("tests/export.py")) == classify(code("unknown")) == UNKNOWN


def test_low_requires_verified_disjoint_change_for_exact_commits_and_paths(
    api, approved_review, verified_run, developer, actor_headers, monkeypatch, database_url
):
    revalidation = revalidate_candidate(api, approved_review, verified_run, "guide.md", False)
    evidence_id = revalidation["reuse_assessment"]["evidence_artifact_id"]
    body = code("guide.md", before="b" * 40, after="d" * 40)
    reviewer = actor_headers("reviewer", "REVIEWER") | {"X-Internal-Service-Key": "test-session"}
    def deny_raw_read(*args, **kwargs):
        pytest.fail("Classification opened the attestation bytes")

    monkeypatch.setattr("crewloom_core.artifact_service.read_bytes", deny_raw_read)
    for headers in (developer, reviewer):
        assert api("GET", f"/artifacts/{evidence_id}", headers=headers).status_code == 404
        result = ok(api("POST", PATH, body, headers=headers))
        assert result["classification"] == "LOW_RELEVANCE"
        assert result["matched_node_ids"] == [] and evidence_id not in str(result)
    assert ok(api("POST", PATH, code("another.md", before="b" * 40, after="d" * 40), headers=developer)) == UNKNOWN
    assert ok(api("POST", PATH, code("guide.md", before="a" * 40, after="d" * 40), headers=developer)) == UNKNOWN
    ok(api("PATCH", "/nodes/root/access", {"expected_min_role": "GUEST", "min_role": "ADMIN"}))
    assert ok(api("POST", PATH, body, headers=developer)) == UNKNOWN
    ok(api("PATCH", "/nodes/root/access", {"expected_min_role": "ADMIN", "min_role": "GUEST"}))
    assert ok(api("POST", PATH, body, headers=developer))["classification"] == "LOW_RELEVANCE"
    with psycopg.connect(database_url) as db:
        db.execute("UPDATE core.artifact_catalog SET redaction_state='QUARANTINED' WHERE artifact_id=%s", (evidence_id,))
    assert ok(api("POST", PATH, body, headers=developer)) == UNKNOWN


def test_legacy_reusable_verdict_requires_independence_from_candidate_authors(
    api, approved_review, verified_run, developer, database_url
):
    attestation = verified_run["attestation"] | {"source_author_user_ids": ["member-1", "reviewer"]}
    candidate = revalidate_candidate(api, approved_review, verified_run | {"attestation": attestation}, "guide.md", False)
    # Before the independence check was added, this disjoint candidate was marked reusable.
    with psycopg.connect(database_url) as db:
        db.execute("""
            UPDATE core.verification_runs
            SET assessment=assessment || '{"verdict":"REUSABLE","reasons":[]}'::jsonb
            WHERE run_id=%s
        """, (candidate["run_id"],))
    body = code("guide.md", before="b" * 40, after="d" * 40)
    assert ok(api("POST", PATH, body, headers=developer)) == UNKNOWN


def test_classification_requires_session_manager_current_developer_delegation(
    api, developer, actor_headers, client, pool_id, sync_headers
):
    seed_task(api)
    assert api("POST", PATH, guidance("contract"), headers=actor_headers()).status_code == 403
    assert api("POST", PATH, guidance("contract"), headers=service_headers("session")).status_code == 401
    nobody = actor_headers("guest", "GUEST") | {"X-Internal-Service-Key": "test-session"}
    assert api("POST", PATH, guidance("contract"), headers=nobody).status_code == 403
    stale = developer | {"X-Actor-Membership-Revision": "2"}
    assert api("POST", PATH, guidance("contract"), headers=stale).json()["error_code"] == "MEMBERSHIP_NOT_SYNCED"
    no_key = {key: value for key, value in developer.items() if key != "Idempotency-Key"}
    assert api("POST", PATH, guidance("contract"), headers=no_key).status_code == 422
    assert api("POST", PATH, code(*["path"] * 1001), headers=developer).status_code == 422
    assert api("POST", PATH, code(*[str(n) for n in range(1000)]), headers=developer).status_code == 200
    ok(client.post(f"/internal/v1/pools/{pool_id}/actors/sync", headers=sync_headers(), json={
        "membership_revision": 2, "actor": {"user_id": "dev", "role": "DEVELOPER", "display_name": "dev",
                                            "is_active": False},
    }))
    assert api("POST", PATH, guidance("contract"), headers=developer).json()["error_code"] == "ACTOR_CONTEXT_STALE"
    revoked = developer | {"X-Actor-Membership-Revision": "2"}
    assert api("POST", PATH, guidance("contract"), headers=revoked).status_code == 403
