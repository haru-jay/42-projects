import json
from uuid import uuid4

from .phase_b import configure_grants, ok, service_headers


def test_execution_reader_can_only_restore_assigned_inputs(api, run_setup, pool_id, monkeypatch):
    data = run_setup
    grant = {
        "key": "test-reader",
        "capabilities": ["execution-read"],
        "pool_ids": [pool_id],
        "repository_ids": [data["repo"]],
        "resource_ids": [data["run"]["run_id"]],
    }
    configure_grants(monkeypatch, data["grants"] | {"reader": grant})
    headers = service_headers("reader")
    for path in [
        "/context-packs/" + data["request"]["context_pack_id"],
        "/verification-plans/" + data["plan"]["plan_id"],
        "/test-suites/" + data["suite"]["suite_version_id"],
        "/repositories/" + data["repo"] + "/connection",
    ]:
        ok(api("GET", path, headers=headers))
    separate = ok(api("POST", "/context-packs/compile", {"task_node_id": "task", "session_id": "other"}), 201)
    assert api("GET", "/context-packs/" + separate["pack_id"], headers=headers).status_code == 403
    grant["resource_ids"] = [str(uuid4())]
    configure_grants(monkeypatch, {"reader": grant})
    assert api("GET", "/verification-plans/" + data["plan"]["plan_id"], headers=headers).status_code == 403


def test_reservation_protects_only_bindings_and_revocation_commits(
    api, approved_review, verified_run, pool_id, monkeypatch
):
    stamp = verified_run["stamp"]
    prepare = {
        "review_id": approved_review["review_id"],
        "verification_id": stamp["verification_id"],
        "expected_target_head_sha": stamp["expected_target_head_sha"],
    }
    operation = ok(api("POST", "/merge-operations/prepare", prepare, reviewer=True), 201)
    assert operation["state"] == "PREPARED"
    grant = {
        "key": "test-integrator",
        "capabilities": ["integration-write"],
        "pool_ids": [pool_id],
        "repository_ids": [stamp["repository_id"]],
        "resource_ids": [approved_review["review_id"]],
    }
    configure_grants(monkeypatch, verified_run["grants"] | {"integrator": grant})
    archive = {"reason": "Retire source", "expected_current_revision": 1}
    assert api("POST", "/nodes/contract/archive", archive).status_code == 409
    content = {"title": "Revised", "content_markdown": "New acceptance criteria"}
    proposal = ok(
        api(
            "POST",
            "/proposals",
            {
                "target_node_id": "contract",
                "base_revision": 1,
                "proposed_content": content,
                "change_reason": "Clarify requirements",
            },
        ),
        201,
    )
    assert proposal["status"] == "WAITING_INTEGRATION"
    ok(
        api(
            "POST",
            "/nodes",
            {
                "node_id": "unrelated",
                "node_type": "CONTRACT",
                "content": content,
                "change_reason": "Independent change",
            },
        ),
        201,
    )
    ok(api("POST", "/nodes/unrelated/archive", archive))
    ok(
        api(
            "POST",
            f"/test-suites/{verified_run['suite']['suite_version_id']}/decision",
            {"decision": "REVOKE"},
            reviewer=True,
        )
    )
    op_path = "/merge-operations/" + operation["operation_id"]
    assert api("POST", op_path + "/start", headers=service_headers("integrator")).status_code == 409
    assert ok(api("GET", op_path))["state"] == "ABORTED"
    decision = ok(
        api(
            "POST",
            "/proposals/" + proposal["proposal_id"] + "/decision",
            {"decision": "APPROVE", "expected_current_revision": 1},
        )
    )
    assert decision["status"] == "APPROVED"


def test_notifications_follow_current_run_and_review_visibility(api, verified_run):
    cursor = ok(api("GET", "/events/visible", reviewer=True))["next_cursor"]
    review = ok(
        api(
            "POST",
            "/reviews",
            {"verification_id": verified_run["stamp"]["verification_id"], "task_node_id": "task"},
        ),
        201,
    )
    page = ok(api("GET", "/events/visible?cursor=" + cursor, reviewer=True))
    assert ("REVIEWS", review["review_id"]) in [(e["topic"], e["subject_id"]) for e in page["events"]]
    ok(api("PATCH", "/nodes/contract/access", {"expected_min_role": "GUEST", "min_role": "ADMIN"}))
    hidden = ok(api("GET", "/events/visible?cursor=" + cursor, reviewer=True))
    assert review["review_id"] not in json.dumps(hidden["events"])


def test_compacted_mutation_replay_keeps_original_effect(api, verified_run, database_url, pool_id):
    import psycopg

    command = {"verification_id": verified_run["stamp"]["verification_id"], "task_node_id": "task"}
    review = ok(api("POST", "/reviews", command, key="lost-response"), 201)
    with psycopg.connect(database_url) as db:
        db.execute(
            """
            UPDATE core.idempotency_records SET response_body=NULL, completed_at=completed_at-interval '32 days',
               full_response_expires_at=full_response_expires_at-interval '32 days'
            WHERE scope_key=%s AND idempotency_key='lost-response'
        """,
            (pool_id,),
        )
    response = api("POST", "/reviews", command, key="lost-response")
    assert (response.status_code, response.json()["error_code"]) == (409, "IDEMPOTENCY_CONFLICT")
    assert [p["review_id"] for p in ok(api("GET", "/reviews"))["items"]] == [review["review_id"]]


def test_restoring_a_member_does_not_revive_an_old_run_delegation(api, run_setup, sync_headers):
    from datetime import UTC, datetime

    member = {"user_id": "member-1", "display_name": "Owner", "role": "OWNER"}
    for revision, active in ((2, False), (3, True)):
        ok(
            api(
                "POST",
                "/actors/sync",
                {"membership_revision": revision, "actor": member | {"is_active": active}},
                headers=sync_headers(),
            )
        )
    start = {
        "runner_principal": "control",
        "candidate_commit_sha": run_setup["binding"]["candidate_commit_sha"],
        "started_at": datetime.now(UTC).isoformat(),
    }
    response = api("POST", run_setup["path"] + "/start", start, headers=service_headers("control"))
    assert (response.status_code, response.json().get("error_code")) == (403, "ACTOR_CONTEXT_STALE")


def test_allocator_can_rotate_resource_grants_while_core_is_running(
    api, run_setup, pool_id, monkeypatch, tmp_path
):
    permissions = tmp_path / "assignments.json"
    run_id = run_setup["run"]["run_id"]
    reader = {
        "key": "test-reader",
        "capabilities": ["execution-read"],
        "pool_ids": [pool_id],
        "repository_ids": [run_setup["repo"]],
        "resource_ids": [],
    }
    configure_grants(monkeypatch, {"reader": reader})
    monkeypatch.setenv("CORE_PHASE_B_ASSIGNMENTS_FILE", str(permissions))
    headers = service_headers("reader")
    permissions.write_text("{}", encoding="utf-8")
    assert api("GET", run_setup["path"], headers=headers).status_code == 403
    permissions.write_text(json.dumps({"reader": [run_id]}), encoding="utf-8")
    ok(api("GET", run_setup["path"], headers=headers))
    permissions.write_text("{}", encoding="utf-8")
    assert api("GET", run_setup["path"], headers=headers).status_code == 403
    permissions.write_text("{", encoding="utf-8")
    assert api("GET", run_setup["path"], headers=headers).status_code == 503
    ok(api("GET", run_setup["path"]))


def test_suite_revocation_cancels_an_assigned_run_without_a_stamp(api, run_setup):
    path = run_setup["path"]
    ok(
        api(
            "POST",
            "/test-suites/" + run_setup["suite"]["suite_version_id"] + "/decision",
            {"decision": "REVOKE"},
            reviewer=True,
        )
    )
    assert ok(api("GET", path))["status"] == "CANCELLED"
    assert api("GET", path + "/stamp").json()["details"] == {"reason": "REQUIRED_CHECK_FAILED"}
