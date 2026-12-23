"""Exercise queued analysis alongside the real immutable pack and verification records."""

import json
from uuid import UUID, uuid4

import psycopg
import pytest

from .phase_b import approve_requirements, create_review, ok, seed_task
from .test_rag import config
from .test_reviews import revalidate_candidate


def snapshot(api, repo):
    seed_task(api)
    approve_requirements(api)
    pack = ok(
        api("POST", "/context-packs/compile", {"task_node_id": "task", "pack_purpose": "ANALYSIS"}), 201
    )
    return {
        "task_node_id": "task",
        "code_snapshot": {
            "repository_id": repo,
            "context_pack_id": pack["pack_id"],
            "base_commit_sha": "a" * 40,
            "head_commit_sha": "b" * 40,
            "modified_files": [
                {
                    "file_path": "src/export.py",
                    "change_type": "MODIFIED",
                    "content_at_commit": "def export(value):\n    return value.encode('utf-8')",
                },
                {
                    "file_path": "secret.py",
                    "change_type": "ADDED",
                    "content_at_commit": "password: private-fixture-value",
                },
            ],
        },
    }


def run(pool_id):
    from crewloom_core.worker import jobs

    assert jobs.run_once(pool_id=UUID(pool_id))


def stub(monkeypatch, output):
    from crewloom_core.worker import models

    prompts = []

    def generate(ctx, model, prompt, *, credential_reference=None):
        prompts.append(prompt)
        return output, {"input_tokens": 27, "output_tokens": 13}

    monkeypatch.setattr(models, "generate", generate)
    return prompts


def finding(location, category):
    return {
        "findings": [
            {
                "node_id": "contract",
                "revision": 1,
                "criterion_id": "utf8",
                "category": category,
                "explanation": "Export includes UTF-8 support",
                "evidence_locations": [location],
                "confidence": 0.8,
            }
        ]
    }


def test_drift_intake_requires_delegated_service_api(api, suite_definition, actor_headers):
    config(api)
    body = snapshot(api, suite_definition["repository_id"])
    session = actor_headers() | {"X-Internal-Service-Key": "test-session"}
    assert api("POST", "/drift-analyses", body, headers=session).status_code == 403
    assert api("POST", "/drift-analyses", body).status_code == 202


def test_drift_rejects_development_pack_before_queueing(api, suite_definition):
    body = snapshot(api, suite_definition["repository_id"])
    dev = ok(api("POST", "/context-packs/compile", {"task_node_id": "task", "session_id": "dev"}), 201)
    body["code_snapshot"]["context_pack_id"] = dev["pack_id"]
    assert api("POST", "/drift-analyses", body).status_code == 422


def test_registered_source_is_checked_against_commit_and_used_instead_of_inline_claims(
    api,
    run_setup,
    pool_id,
    monkeypatch,
):
    ok(config(api))
    pack = ok(
        api("POST", "/context-packs/compile", {"task_node_id": "task", "pack_purpose": "ANALYSIS"}), 201
    )
    source = run_setup["register"]("SOURCE", "a" * 40, {"encoding": "utf-8"})
    body = {
        "task_node_id": "task",
        "code_snapshot": {
            "repository_id": run_setup["repo"],
            "context_pack_id": pack["pack_id"],
            "base_commit_sha": "a" * 40,
            "head_commit_sha": "b" * 40,
            "source_artifact_id": source,
            "modified_files": [
                {
                    "file_path": "unrelated.py",
                    "change_type": "MODIFIED",
                    "content_at_commit": "unsubstantiated inline claim",
                }
            ],
        },
    }
    assert api("POST", "/drift-analyses", body).status_code == 404
    body["code_snapshot"]["head_commit_sha"] = "a" * 40
    prompts = stub(monkeypatch, finding("unrelated.py:1", "SPEC_GAP"))
    job = ok(api("POST", "/drift-analyses", body), 202)
    run(pool_id)
    done = ok(api("GET", "/drift-analyses/" + job["analysis_id"]))
    assert done["findings"][0]["category"] == "INSUFFICIENT_EVIDENCE" and not done["proposal_ids"]
    assert "unsubstantiated inline claim" not in json.dumps(prompts) and "encoding" in json.dumps(prompts)


@pytest.mark.parametrize("changes", [["DELETED"], ["ADDED", "ADDED"]])
def test_source_artifact_cannot_substantiate_a_deleted_or_ambiguous_path(
    api,
    run_setup,
    pool_id,
    monkeypatch,
    changes,
):
    ok(config(api))
    pack = ok(
        api("POST", "/context-packs/compile", {"task_node_id": "task", "pack_purpose": "ANALYSIS"}), 201
    )
    source = {"encoding": "utf-8"}
    ident = run_setup["register"]("SOURCE", "a" * 40, source)
    snap = {
        "context_pack_id": pack["pack_id"],
        "repository_id": run_setup["repo"],
        "source_artifact_id": ident,
        "base_commit_sha": "b" * 40,
        "head_commit_sha": "a" * 40,
        "modified_files": [
            {"file_path": f"file-{n}.json", "change_type": change, "content_at_commit": json.dumps(source)}
            for n, change in enumerate(changes)
        ],
    }
    stub(monkeypatch, finding("file-0.json", "SPEC_GAP"))
    job = ok(api("POST", "/drift-analyses", {"task_node_id": "task", "code_snapshot": snap}), 202)
    run(pool_id)
    done = ok(api("GET", "/drift-analyses/" + job["analysis_id"]))
    assert done["findings"][0]["category"] == "INSUFFICIENT_EVIDENCE" and not done["proposal_ids"]


@pytest.mark.parametrize(
    ("mode", "status"),
    [
        ("AUTO", "APPROVED"),
        ("APPROVAL_REQUIRED", "PENDING"),
        ("NOTIFY_ONLY", "NOTIFIED"),
    ],
)
def test_drift_spec_gap_policy_preserves_binding_and_cites_snapshot(
    api,
    suite_definition,
    pool_id,
    database_url,
    monkeypatch,
    mode,
    status,
):
    body = snapshot(api, suite_definition["repository_id"])
    ok(api("PATCH", "/nodes/contract/access", {"expected_min_role": "GUEST", "min_role": "DEVELOPER"}))
    ok(config(api))
    old = ok(api("GET", "/nodes/contract"))["content"]
    policy = ok(api("GET", "/policy"))
    ok(
        api(
            "PUT",
            "/policy",
            {
                "expected_revision": policy["revision"],
                "review_reuse": policy["review_reuse"],
                "policy": policy["policy"]
                | {"module_contract_change": mode, "ai_spec_proposal": "NOTIFY_ONLY"},
            },
        )
    )
    prompts = stub(monkeypatch, finding("src/export.py:2", "SPEC_GAP"))
    queued = ok(api("POST", "/drift-analyses", body), 202)
    assert queued["state"] == "QUEUED"
    assert ok(api("POST", "/drift-analyses", body), 202)["analysis_id"] == queued["analysis_id"]
    with psycopg.connect(database_url) as db:
        (payload,) = db.execute(
            "SELECT payload FROM core.derived_jobs WHERE job_id=%s", (queued["analysis_id"],)
        ).fetchone()
        assert "private-fixture-value" not in json.dumps(payload)
    run(pool_id)
    view = ok(api("GET", "/drift-analyses/" + queued["analysis_id"]))
    assert view["state"] == "READY" and view["analyzed_commit_sha"] == "b" * 40
    assert view["pack_id"] == body["code_snapshot"]["context_pack_id"]
    assert view["usage"] == {
        "input_tokens": 27,
        "output_tokens": 13,
        "provider_model": "writer",
        "prompt_version": "rag-v1",
    }
    assert view["findings"][0]["category"] == "SPEC_GAP" and "utf8" in view["findings"][0]["explanation"]
    assert len(view["proposal_ids"]) == 1
    proposal = ok(api("GET", "/proposals/" + view["proposal_ids"][0]))
    from crewloom_core.contracts.shared_schemas import canonical_hash

    expected_key = canonical_hash(
        {"operation": "UPDATE_NODE", "target_node_id": "contract", "base_revision": 1}
    )
    with psycopg.connect(database_url) as db:
        audit = db.execute(
            """SELECT operator_job_id,operator_proposal_key FROM core.change_proposals
                              WHERE proposal_id=%s""",
            (proposal["proposal_id"],),
        ).fetchone()
    assert audit == (UUID(view["analysis_id"]), expected_key)
    assert proposal["status"] == status and proposal["base_revision"] == 1
    assert proposal["proposed_content"]["acceptance_criteria"] == old["acceptance_criteria"]
    assert view["analysis_id"] in proposal["change_reason"] and "utf8" in proposal["change_reason"]
    assert "src/export.py" not in json.dumps(proposal) and "Export includes UTF-8 support" not in json.dumps(
        proposal
    )
    assert "Export UTF-8" in json.dumps(prompts) and "private-fixture-value" not in json.dumps(prompts)
    assert "value.encode" in json.dumps(prompts)
    assert api("GET", "/drift-analyses/" + queued["analysis_id"], reviewer=True).status_code == 404


@pytest.mark.parametrize("location", ["secret.py:1", "src/export.py:900", "missing.py"])
def test_drift_requires_unmasked_in_range_evidence(api, suite_definition, monkeypatch, pool_id, location):
    body = snapshot(api, suite_definition["repository_id"])
    ok(config(api))
    stub(monkeypatch, finding(location, "MATCH"))
    job = ok(api("POST", "/drift-analyses", body), 202)
    run(pool_id)
    view = ok(api("GET", "/drift-analyses/" + job["analysis_id"]))
    assert view["state"] == "READY"
    assert view["findings"][0]["category"] == "INSUFFICIENT_EVIDENCE" and view["proposal_ids"] == []


@pytest.mark.parametrize(
    ("location", "category", "grounded"),
    [
        ("gone.py:1", "SPEC_GAP", False),
        ("src/export.py:2", "MATCH", False),
        ("src/export.py", "SPEC_GAP", False),
        ("src/export.py:30-31", "MATCH", True),
    ],
)
def test_drift_only_grounds_code_present_at_the_head_of_a_diff(
    api,
    suite_definition,
    monkeypatch,
    pool_id,
    location,
    category,
    grounded,
):
    body = snapshot(api, suite_definition["repository_id"])
    body["code_snapshot"]["modified_files"] = [
        {"file_path": "gone.py", "change_type": "DELETED", "content_at_commit": "obsolete_deleted_export()"},
        {
            "file_path": "src/export.py",
            "change_type": "MODIFIED",
            "git_diff": "--- a/src/export.py\n+++ b/src/export.py\n@@ -8,2 +30,2 @@\n keep()\n-old_export()\n+new_export()",
        },
    ]
    ok(config(api))
    ok(api("PUT", "/policy", {"expected_revision": 1, "policy": {"module_contract_change": "AUTO"}}))
    prompts = stub(monkeypatch, finding(location, category))
    job = ok(api("POST", "/drift-analyses", body), 202)
    run(pool_id)
    view = ok(api("GET", "/drift-analyses/" + job["analysis_id"]))
    assert view["state"] == "READY"
    assert view["findings"][0]["category"] == (category if grounded else "INSUFFICIENT_EVIDENCE")
    assert view["proposal_ids"] == [] and ok(api("GET", "/nodes/contract"))["revision"] == 1
    evidence = json.dumps(prompts[0]["files"])
    assert "obsolete_deleted_export" not in evidence and "old_export" not in evidence
    assert "MODIFIED" in evidence and "new_export" in evidence


def test_explanation_reservation_retry_and_immutable_review(
    api, verified_run, pool_id, monkeypatch, database_url
):
    stamp = verified_run["stamp"]
    review = create_review(api, stamp)
    path = "/reviews/" + review["review_id"]
    body = {"verification_id": stamp["verification_id"]}
    ok(config(api))
    assert api("POST", path + "/explanations", {"verification_id": str(uuid4())}).status_code == 404
    first = ok(api("POST", path + "/explanations", body), 202)
    assert first["state"] == "QUEUED" and first["generation_version"] == 1
    assert ok(api("POST", path + "/explanations", body), 202) == first
    assert ok(api("POST", path + "/explanations", body, reviewer=True), 202) == first
    ident = first["explanation_id"]
    standard = {
        "story_summary": "Export encodes the value in UTF-8.",
        "visual_sequence_mermaid": "sequenceDiagram\nparticipant API\nparticipant Export\nAPI->>Export: Encode value",
        "checklist": [
            {
                "node_id": "contract",
                "revision": 1,
                "criterion_id": "utf8",
                "assessment": "MATCHED",
                "evidence_artifact_id": stamp["checks"][0]["evidence_artifact_id"],
            }
        ],
    }
    stub(
        monkeypatch,
        standard
        | {"visual_sequence_mermaid": "sequenceDiagram\nparticipant A\nlink A: unsafe @ https://example.org"},
    )
    run(pool_id)
    assert ok(api("GET", "/review-explanations/" + ident))["state"] == "FAILED"
    approved = ok(api("POST", path + "/decision", {"decision": "APPROVE"}, reviewer=True))
    assert approved["approval_valid"] and approved["original_verification_stamp"] == stamp
    prompts = stub(monkeypatch, standard)
    ok(api("POST", "/operator-jobs/" + ident + "/retry"))
    run(pool_id)
    done = ok(api("GET", "/review-explanations/" + ident))
    assert (
        done["state"] == "READY"
        and done["generation_version"] == 1
        and done["checklist"] == standard["checklist"]
    )
    assert done["story_summary"] == standard["story_summary"]
    assert stamp["candidate_commit_sha"] in json.dumps(prompts) and "Export UTF-8" in json.dumps(prompts)
    lens = ok(api("GET", path))
    assert lens["explanation"] == done and lens["decisions"] == approved["decisions"]
    assert lens["original_verification_stamp"] == stamp and lens["integration_ready"]
    with psycopg.connect(database_url) as db, pytest.raises(psycopg.Error):
        db.execute("UPDATE core.review_explanations SET content='{}' WHERE explanation_id=%s", (ident,))
    second = ok(api("POST", path + "/explanations", body | {"locale": "en"}), 202)
    assert second["generation_version"] == 2 and second["explanation_id"] != ident


def test_review_keeps_older_story_identifiable_until_current_candidate_has_a_story(
    api, verified_run, approved_review
):
    path = "/reviews/" + approved_review["review_id"]
    ok(config(api))
    original = {"verification_id": verified_run["stamp"]["verification_id"]}
    previous = ok(api("POST", path + "/explanations", original), 202)
    revalidate_candidate(api, approved_review, verified_run, "src/unrelated.py", False)
    view = ok(api("GET", path))
    assert view["latest_candidate_stamp"]["verification_id"] != original["verification_id"]
    assert view["explanation"] == previous
    current = ok(
        api(
            "POST",
            path + "/explanations",
            {
                "verification_id": view["latest_candidate_stamp"]["verification_id"],
            },
        ),
        202,
    )
    # A newer localized generation for the old candidate must not displace the current candidate's story.
    ok(api("POST", path + "/explanations", original | {"locale": "fr"}), 202)
    assert ok(api("GET", path))["explanation"] == current


def test_admin_retries_developer_drift_without_reading_pack_and_rechecks_delegation(
    api,
    suite_definition,
    actor_headers,
    sync_headers,
    pool_id,
    database_url,
    monkeypatch,
    client,
):
    def sync_developer(revision):
        ok(
            api(
                "POST",
                "/actors/sync",
                {
                    "membership_revision": revision,
                    "actor": {"user_id": "author", "display_name": "Author", "role": "DEVELOPER"},
                },
                headers=sync_headers(),
            )
        )

    sync_developer(1)
    headers = lambda: actor_headers("author", "DEVELOPER")
    body = snapshot(api, suite_definition["repository_id"])
    pack = ok(
        api(
            "POST",
            "/context-packs/compile",
            {
                "task_node_id": "task",
                "pack_purpose": "ANALYSIS",
            },
            headers=headers(),
        ),
        201,
    )
    body["code_snapshot"]["context_pack_id"] = pack["pack_id"]
    ok(config(api))
    stub(monkeypatch, {})
    ident = ok(api("POST", "/drift-analyses", body, headers=headers()), 202)["analysis_id"]
    path = f"/operator-jobs/{ident}/retry"
    key = "retry-developer-drift"
    run(pool_id)
    assert ok(api("GET", f"/drift-analyses/{ident}", headers=headers()))["state"] == "FAILED"
    assert api("GET", f"/drift-analyses/{ident}").status_code == 404
    assert api("POST", path, headers=headers()).status_code == 403
    queued = ok(api("POST", path, key=key))
    assert queued == {
        "job_id": ident,
        "state": "QUEUED",
        "attempt_count": 1,
        "last_error": None,
        "missing_sequence_numbers": [],
    }
    assert ok(api("POST", path, key=key)) == queued
    with psycopg.connect(database_url) as db:
        db.execute(
            "UPDATE core.idempotency_records SET response_body=NULL WHERE scope_key=%s AND idempotency_key=%s",
            (pool_id, key),
        )
    base = f"/internal/v1/pools/{pool_id}"

    def lookup():
        return client.get(
            f"{base}/idempotency-records/{key}",
            headers=actor_headers(),
            params={"method": "POST", "canonical_path": base + path},
        )

    compacted = ok(lookup())
    assert compacted["result_resource_id"] == ident and not compacted["full_response_available"]
    sync_developer(2)
    assert lookup().status_code == 404
    prompts = stub(monkeypatch, finding("src/export.py:2", "MATCH"))
    run(pool_id)
    assert not prompts
    assert api("POST", path, key="try-stale-delegation").status_code in (403, 404)
    with psycopg.connect(database_url) as db:
        state, error = db.execute(
            "SELECT state,error FROM core.derived_jobs WHERE job_id=%s", (ident,)
        ).fetchone()
    assert (state, error) == ("FAILED", "ACTOR_CONTEXT_STALE")


def test_admin_retry_requires_live_binding_access_even_when_requester_still_has_access(
    api,
    suite_definition,
    actor_headers,
    sync_headers,
    pool_id,
    monkeypatch,
):
    ok(
        api(
            "POST",
            "/actors/sync",
            {
                "membership_revision": 1,
                "actor": {"user_id": "operator", "display_name": "Operator", "role": "ADMIN"},
            },
            headers=sync_headers(),
        )
    )
    body = snapshot(api, suite_definition["repository_id"])
    ok(config(api))
    stub(monkeypatch, {})
    ident = ok(api("POST", "/drift-analyses", body), 202)["analysis_id"]
    run(pool_id)
    path = f"/operator-jobs/{ident}/retry"
    access = "/nodes/contract/access"
    ok(api("PATCH", access, {"expected_min_role": "GUEST", "min_role": "OWNER"}))
    operator = lambda: actor_headers("operator", "ADMIN", key="retry-binding")
    assert api("POST", path, headers=operator()).status_code in (403, 404)
    ok(api("PATCH", access, {"expected_min_role": "OWNER", "min_role": "GUEST"}))
    assert ok(api("POST", path, headers=operator()))["state"] == "QUEUED"
    ok(api("PATCH", access, {"expected_min_role": "GUEST", "min_role": "OWNER"}))
    assert api("POST", path, headers=operator()).status_code in (403, 404)
    stub(monkeypatch, finding("src/export.py:2", "MATCH"))
    run(pool_id)
    assert ok(api("GET", f"/drift-analyses/{ident}"))["state"] == "READY"


def test_admin_cannot_retry_drift_bound_to_an_inaccessible_source_document(
    api,
    run_setup,
    database_url,
    pool_id,
    actor_headers,
    sync_headers,
    monkeypatch,
):
    ok(
        api(
            "POST",
            "/actors/sync",
            {
                "membership_revision": 1,
                "actor": {"user_id": "operator", "display_name": "Operator", "role": "ADMIN"},
            },
            headers=sync_headers(),
        )
    )
    pack = ok(
        api("POST", "/context-packs/compile", {"task_node_id": "task", "pack_purpose": "ANALYSIS"}), 201
    )
    private = "reference"
    ok(
        api(
            "POST",
            "/nodes",
            {
                "node_id": private,
                "node_type": "REQ",
                "change_reason": "Source ACL",
                "min_role": "OWNER",
                "content": {"title": private, "content_markdown": ""},
            },
        ),
        201,
    )
    ok(config(api))
    source = run_setup["register"]("SOURCE", "a" * 40, {"format": "UTF-8"})
    with psycopg.connect(database_url) as db:
        db.execute(
            "INSERT INTO core.artifact_documents VALUES (%s,%s,%s,%s)", (source, private, "member-1", "OWNER")
        )
    body = {
        "task_node_id": "task",
        "code_snapshot": {
            "context_pack_id": pack["pack_id"],
            "repository_id": run_setup["repo"],
            "base_commit_sha": "b" * 40,
            "head_commit_sha": "a" * 40,
            "source_artifact_id": source,
        },
    }
    stub(monkeypatch, {})
    ident = ok(api("POST", "/drift-analyses", body), 202)["analysis_id"]
    run(pool_id)
    path = f"/operator-jobs/{ident}/retry"
    assert api("POST", path, headers=actor_headers("operator", "ADMIN")).status_code == 404
    ok(api("PATCH", "/nodes/reference/access", {"expected_min_role": "OWNER", "min_role": "ADMIN"}))
    assert ok(api("POST", path, headers=actor_headers("operator", "ADMIN")))["state"] == "QUEUED"


@pytest.mark.parametrize("registered", [True, False])
def test_drift_gap_evidence_never_publishes_to_a_guest_visible_spec(
    api,
    run_setup,
    database_url,
    pool_id,
    actor_headers,
    sync_headers,
    monkeypatch,
    registered,
):
    ok(
        api(
            "POST",
            "/actors/sync",
            {
                "membership_revision": 1,
                "actor": {"user_id": "visitor", "display_name": "Visitor", "role": "GUEST"},
            },
            headers=sync_headers(),
        )
    )
    pack = ok(
        api("POST", "/context-packs/compile", {"task_node_id": "task", "pack_purpose": "ANALYSIS"}), 201
    )
    snapshot = {
        "repository_id": run_setup["repo"],
        "base_commit_sha": "b" * 40,
        "head_commit_sha": "a" * 40,
        "context_pack_id": pack["pack_id"],
    }
    if registered:
        source = run_setup["register"]("SOURCE", "a" * 40, {"encoding": "internal-export-feature"})
        snapshot["source_artifact_id"] = source
        location = f"artifact/{source}"
    else:
        location = "internal-export-feature.py"
        snapshot["modified_files"] = [
            {"file_path": location, "content_at_commit": "internal_export_feature()", "change_type": "ADDED"}
        ]
    ok(config(api))
    ok(api("PUT", "/policy", {"expected_revision": 1, "policy": {"module_contract_change": "AUTO"}}))
    stub(monkeypatch, finding(location, "SPEC_GAP"))
    job = ok(api("POST", "/drift-analyses", {"task_node_id": "task", "code_snapshot": snapshot}), 202)
    run(pool_id)
    done = ok(api("GET", "/drift-analyses/" + job["analysis_id"]))
    (pid,) = done["proposal_ids"]
    public_node = ok(api("GET", "/nodes/contract", headers=actor_headers("visitor", "GUEST")))
    assert public_node["revision"] == 1
    assert api("GET", "/proposals/" + pid, headers=actor_headers("visitor", "GUEST")).status_code == 404
    assert ok(api("GET", "/proposals/" + pid))["min_role"] == "DEVELOPER"
    if registered:
        with psycopg.connect(database_url) as db:
            db.execute(
                "INSERT INTO core.artifact_documents VALUES (%s,%s,%s,%s)",
                (source, "contract", "member-1", "DEVELOPER"),
            )
        shared_result = ok(api("GET", "/drift-analyses/" + job["analysis_id"], reviewer=True))
        assert location in shared_result["findings"][0]["evidence_locations"]
        ok(
            api(
                "POST",
                "/nodes",
                {
                    "node_id": "private-source",
                    "node_type": "REQ",
                    "min_role": "OWNER",
                    "content": {"title": "Private", "content_markdown": ""},
                    "change_reason": "classify",
                },
            ),
            201,
        )
        with psycopg.connect(database_url) as db:
            db.execute(
                "INSERT INTO core.artifact_documents VALUES (%s,%s,%s,%s)",
                (source, "private-source", "member-1", "OWNER"),
            )
        summary = api("GET", "/proposals/" + pid, reviewer=True)
        assert location not in summary.text
        assert "Export includes UTF-8 support" not in summary.text
        assert api("GET", "/drift-analyses/" + job["analysis_id"], reviewer=True).status_code == 404
        detail = ok(api("GET", "/drift-analyses/" + job["analysis_id"]))
        assert location in detail["findings"][0]["evidence_locations"]
