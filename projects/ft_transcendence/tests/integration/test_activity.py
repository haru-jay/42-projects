import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest

from .phase_b import ok
from .test_packs import issue, task
from .test_purger import evidence, finish_hold, purge, request_deletion, role_url
from .test_repositories import service


REPORT = "/events/agent-activity"
LOOKUP = "/sessions/web/activity-sequence"


def status(api, sequence, key, headers=None):
    response = api("GET", f"{LOOKUP}?sequence_no={sequence}&request_key={key}",
                   headers=headers or service("test-session"))
    return ok(response)


def report(api, body, key):
    return api("POST", REPORT, body, headers=service("test-session", key))


@pytest.fixture
def event(api, pool_id, monkeypatch):
    monkeypatch.setenv("CORE_SESSION_MANAGER_SESSIONS", json.dumps({pool_id: ["web"]}))
    task(api)
    pack = issue(api)
    repo = str(uuid4())
    ok(api("POST", "/repositories", {"repository_id": repo, "connector_id": "git",
           "default_branch": "main", "remote_reference": "org/project", "credential_reference": "vault"}), 201)
    return {
        "event_id": "event-1", "producer_id": "backend", "sequence_no": 1, "task_node_id": "TASK",
        "session_id": "web", "checkpoint_type": "MCP_REPORT", "timestamp": "2026-12-04T03:00:00Z",
        "observed_turn_id": "turn-01",
        "code_snapshot": {"repository_id": repo, "start_commit_status": "UNKNOWN", "base_commit_sha": None,
                          "head_commit_sha": "a" * 40, "context_pack_id": pack["pack_id"],
                          "modified_files": [{"file_path": "src/main.py", "change_type": "MODIFIED"}]},
    }


def test_lost_response_replay_and_original_pack_survive_transitions(api, event, pool_id, database_url, lost_reply):
    old = event["code_snapshot"]["context_pack_id"]
    event = event | {"started_turn_id": "prior-turn", "started_pack_id": old, "provenance_status": "OBSERVED"}
    candidate = ok(api("POST", f"/context-packs/{old}/refresh", {"session_id": "web"}), 201)["pack_id"]
    ok(api("POST", "/context-packs/confirm-transition", {"task_node_id": "TASK", "session_id": "web",
           "expected_pack_id": old, "pack_id": candidate}))
    with lost_reply():
        report(api, event, "original")
    newer = ok(api("POST", f"/context-packs/{candidate}/refresh", {"session_id": "web"}), 201)["pack_id"]
    ok(api("POST", "/context-packs/confirm-transition", {"task_node_id": "TASK", "session_id": "web",
           "expected_pack_id": candidate, "pack_id": newer}))
    receipt = status(api, 1, "original")
    assert receipt == {"session_id": "web", "sequence_no": 1, "status": "ACCEPTED",
                       "request_key_matches": True, "accepted_pack_id": candidate, "job_id": receipt["job_id"]}
    job = ok(api("GET", f"/operator-jobs/{receipt['job_id']}"))
    assert (job["state"], job["attempt_count"]) == ("QUEUED", 0)
    assert api("GET", f"/operator-jobs/{receipt['job_id']}", reviewer=True).status_code == 404
    replay = ok(report(api, event, "original"), 202)
    assert (replay["status"], replay["accepted_pack_id"], replay["job_id"]) == ("DUPLICATE", candidate, receipt["job_id"])
    assert status(api, 1, "someone-else") == {"session_id": "web", "sequence_no": 1,
            "status": "ACCEPTED", "request_key_matches": False}
    assert report(api, event, "someone-else").status_code == 409
    assert report(api, event | {"correction_of_request_key": "someone-else"}, "attempted-fix").status_code == 409
    assert report(api, event | {"reported_summary": "different"}, "original").json()["error_code"] == "IDEMPOTENCY_CONFLICT"
    with psycopg.connect(database_url) as db:
        rows = db.execute("""SELECT payload,accepted_pack_id::text FROM core.operator_jobs
                             WHERE pool_id=%s""", (pool_id,)).fetchall()
        with pytest.raises(psycopg.errors.RaiseException), db.transaction():
            db.execute("UPDATE core.operator_jobs SET accepted_pack_id=%s WHERE pool_id=%s", (old, pool_id))
    assert len(rows) == 1
    payload, accepted = rows[0]
    assert (payload["code_snapshot"]["context_pack_id"], accepted) == (old, candidate)
    assert payload["observed_turn_id"] == event["observed_turn_id"]
    assert (payload["started_turn_id"], payload["started_pack_id"]) == ("prior-turn", old)


def test_unknown_attempt_and_atomic_correction(api, event, lost_reply):
    assert status(api, 1, "lost") == {"session_id": "web", "sequence_no": 1,
            "status": "UNDETERMINED", "request_key_matches": None}
    assert report(api, event | {"correction_of_request_key": "lost"}, "premature").status_code == 409
    follow = event | {"sequence_no": 2, "event_id": "event-2", "code_snapshot": event["code_snapshot"] | {
        "start_commit_status": "OBSERVED", "base_commit_sha": "a" * 40, "head_commit_sha": "b" * 40}}
    assert report(api, follow, "later").status_code == 409
    bad = event | {"code_snapshot": event["code_snapshot"] | {"context_pack_id": str(uuid4())}}
    assert report(api, bad, "lost").status_code == 404
    assert status(api, 1, "lost") == {"session_id": "web", "sequence_no": 1,
            "status": "NOT_ACCEPTED", "request_key_matches": None}
    assert report(api, event, "lost").status_code == 409
    assert report(api, event, "missing-correction").status_code == 409
    assert report(api, event | {"correction_of_request_key": "lost"}, "lost").status_code == 409
    for parent_key, key in [("lost", "correction-1"), ("correction-1", "correction-2")]:
        rejected_correction = bad | {"correction_of_request_key": parent_key}
        assert report(api, rejected_correction, key).status_code == 404
        assert status(api, 1, key)["status"] == "NOT_ACCEPTED"
    fixed = event | {"correction_of_request_key": "correction-2"}
    with lost_reply():
        report(api, fixed, "correction-3")
    for key in ("unknown", "correction-2", "correction-1", "lost"):
        assert status(api, 1, key) == {"session_id": "web", "sequence_no": 1,
                "status": "ACCEPTED", "request_key_matches": False}
    receipt = status(api, 1, "correction-3")
    assert receipt["request_key_matches"] is True
    assert receipt["accepted_pack_id"] == event["code_snapshot"]["context_pack_id"]
    assert ok(report(api, fixed, "correction-3"), 202)["job_id"] == receipt["job_id"]
    assert report(api, fixed, "correction-4").status_code == 409
    assert report(api, bad | {"correction_of_request_key": "correction-1"}, "correction-2").status_code == 404
    assert ok(report(api, follow, "later"), 202)["status"] == "QUEUED"


def test_service_scope_checked_before_replay_and_lookup(api, event, actor_headers, pool_id, monkeypatch):
    queued = ok(report(api, event, "scope"), 202)
    lookup = f"/idempotency-records/scope?method=POST&canonical_path=/internal/v1/pools/{pool_id}{REPORT}"
    assert ok(api("GET", lookup, headers=service("test-session")))["result_resource_id"] == queued["job_id"]
    for headers in (service("test-backend"), actor_headers() | service("test-session")):
        assert api("POST", REPORT, event, headers=headers).status_code == 403
        assert api("GET", LOOKUP + "?sequence_no=1&request_key=scope", headers=headers).status_code == 403
    for grants in ({}, {str(uuid4()): ["web"], pool_id: ["other"]}):
        monkeypatch.setenv("CORE_SESSION_MANAGER_SESSIONS", json.dumps(grants))
        assert report(api, event, "scope").status_code == 403
        assert api("GET", LOOKUP + "?sequence_no=1&request_key=scope", headers=service("test-session")).status_code == 403
        assert api("GET", lookup, headers=service("test-session")).status_code == 404


def test_failed_request_metadata_uses_live_session_grant(api, event, pool_id, monkeypatch):
    bad = event | {"code_snapshot": event["code_snapshot"] | {"context_pack_id": str(uuid4())}}
    assert report(api, bad, "bad-pack").status_code == 404
    lookup = f"/idempotency-records/bad-pack?method=POST&canonical_path=/internal/v1/pools/{pool_id}{REPORT}"
    record = ok(api("GET", lookup, headers=service("test-session")))
    assert (record["status"], record["result_resource_id"], record["full_response_available"]) == ("FAILED", None, True)
    monkeypatch.setenv("CORE_SESSION_MANAGER_SESSIONS", json.dumps({pool_id: ["another"]}))
    denied = api("GET", lookup, headers=service("test-session"))
    unknown = api("GET", lookup.replace("bad-pack", "unknown-key"), headers=service("test-session"))
    assert denied.status_code == unknown.status_code == 404
    assert denied.json() == unknown.json()


def test_new_task_cannot_claim_an_active_session_or_invalidate_its_receipt(api, event):
    first = ok(report(api, event, "first"), 202)
    task(api, "OTHER")
    for reviewer in (True, False):
        denied = api("POST", "/context-packs/compile", {"session_id": "web", "task_node_id": "OTHER"},
                     reviewer=reviewer)
        assert denied.status_code == 404
    assert ok(report(api, event, "first"), 202) == first | {"status": "DUPLICATE"}
    assert status(api, 1, "first")["request_key_matches"] is True


def test_concurrent_compiles_cannot_create_two_holders(api):
    task(api)
    task(api, "OTHER")
    barrier = Barrier(2)

    def compile_for(task_id):
        barrier.wait(timeout=10)
        return api("POST", "/context-packs/compile", {"session_id": "race", "task_node_id": task_id},
                   reviewer=task_id == "OTHER")

    with ThreadPoolExecutor(2) as workers:
        results = list(workers.map(compile_for, ["TASK", "OTHER"]))
    assert sorted(result.status_code for result in results) == [201, 404]


def test_ambiguous_legacy_session_cannot_replay_or_mix_holders(api, event, pool_id, database_url):
    first = ok(report(api, event, "first"), 202)
    task(api, "OTHER")
    template = ok(api("POST", "/context-packs/compile", {"session_id": "separate", "task_node_id": "OTHER"},
                   reviewer=True), 201)
    # Before activity ingestion, session identifiers were unique only within each task.
    with psycopg.connect(database_url) as db:
        other_pack, = db.execute("""
            INSERT INTO core.context_packs(pool_id,task_node_id,session_id,actor_user_id,pack_purpose,
                requirements_revision,requirements_state,binding_manifest_hash,content_hash,manifest,reference_node_ids)
            SELECT pool_id,task_node_id,'web',actor_user_id,pack_purpose,requirements_revision,requirements_state,
                binding_manifest_hash,content_hash,manifest,reference_node_ids FROM core.context_packs WHERE pack_id=%s
            RETURNING pack_id
        """, (template["pack_id"],)).fetchone()
        db.execute("""
            INSERT INTO core.session_current_packs(pool_id,task_node_id,session_id,actor_user_id,pack_id)
            VALUES (%s,'OTHER','web','reviewer',%s)
        """, (pool_id, other_pack))
    second = event | {"task_node_id": "OTHER", "sequence_no": 2, "event_id": "other-holder",
                      "code_snapshot": event["code_snapshot"] | {"context_pack_id": str(other_pack)}}
    lookup = f"/idempotency-records/first?method=POST&canonical_path=/internal/v1/pools/{pool_id}{REPORT}"
    for denied in (
        report(api, event, "first"), report(api, second, "second"),
        api("GET", LOOKUP + "?sequence_no=1&request_key=first", headers=service("test-session")),
        api("GET", lookup, headers=service("test-session")), api("GET", f"/operator-jobs/{first['job_id']}"),
    ):
        assert denied.status_code == 404
    for task_id, expected, reviewer in [("TASK", first["accepted_pack_id"], False), ("OTHER", str(other_pack), True)]:
        restored = ok(api("GET", f"/context-packs/restore?task_node_id={task_id}&session_id=web", reviewer=reviewer))
        assert restored["pack_id"] == expected


def test_first_report_serializes_with_pack_confirmation(api, event, database_url, pool_id):
    old = event["code_snapshot"]["context_pack_id"]
    new = ok(api("POST", f"/context-packs/{old}/refresh", {"session_id": "web"}), 201)["pack_id"]
    barrier = Barrier(2)

    def transition():
        barrier.wait(timeout=10)
        return ok(api("POST", "/context-packs/confirm-transition", {"task_node_id": "TASK", "session_id": "web",
                  "expected_pack_id": old, "pack_id": new}))

    with ThreadPoolExecutor(2) as workers:
        future = workers.submit(transition)
        barrier.wait(timeout=10)
        received = ok(report(api, event, "intake"), 202)
        assert future.result(timeout=10)["pack_id"] == new
    with psycopg.connect(database_url) as db:
        # Both writes take the pool lock before their first command that allocates an XID.
        intake_xid, confirm_xid = db.execute("""
            SELECT j.xmin::text::bigint,p.xmin::text::bigint FROM core.operator_jobs j
            JOIN core.session_current_packs p USING(pool_id,task_node_id,session_id)
            WHERE j.pool_id=%s
        """, (pool_id,)).fetchone()
    assert received["accepted_pack_id"] == (old if intake_xid < confirm_xid else new)
    assert ok(report(api, event, "intake"), 202) == received | {"status": "DUPLICATE"}


def test_competing_keys_are_compared_to_the_single_committed_winner(api, event):
    barrier = Barrier(3)

    def send(key):
        barrier.wait(timeout=10)
        return report(api, event, key)

    with ThreadPoolExecutor(3) as workers:
        keys = ["redelivery", "redelivery", "competitor"]
        responses = list(workers.map(send, keys))
    assert [r.json().get("status") for r in responses].count("QUEUED") == 1
    winner = next(key for key, r in zip(keys, responses) if r.json().get("status") == "QUEUED")
    for key, response in zip(keys, responses):
        assert response.status_code == (202 if key == winner else 409)
        assert status(api, 1, key)["request_key_matches"] is (key == winner)


def test_restricted_runtime_and_purger_clear_closed_attempts_and_accepted_content(api, event, pool_id, monkeypatch):
    runtime = role_url("RUNTIME_")
    monkeypatch.setenv("CORE_DATABASE_URL", runtime)
    bad = event | {"code_snapshot": event["code_snapshot"] | {"context_pack_id": str(uuid4())}}
    assert report(api, bad, "closed").status_code == 404
    ok(report(api, event | {"correction_of_request_key": "closed"}, "fixed"), 202)
    assert status(api, 1, "fixed")["request_key_matches"] is True
    deletion = request_deletion(runtime, pool_id)
    evidence(pool_id, deletion, "DRAINED")
    finish_hold(runtime, deletion)
    evidence(pool_id, deletion, "ARTIFACTS_PURGED")
    assert purge(pool_id, deletion) == "DELETED"
    with psycopg.connect(runtime) as db:
        assert not db.execute("SELECT 1 FROM core.operator_jobs WHERE pool_id=%s", (pool_id,)).fetchone()
        assert not db.execute("SELECT 1 FROM core.closed_activity_attempts WHERE pool_id=%s", (pool_id,)).fetchone()
