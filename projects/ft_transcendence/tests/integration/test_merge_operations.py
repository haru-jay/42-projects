from uuid import uuid4

import pytest

from .phase_b import configure_grants, ok


def test_prepare_requires_existing_visible_review(client, pool_id, actor_headers):
    response = client.post(
        f"/internal/v1/pools/{pool_id}/merge-operations/prepare",
        headers=actor_headers(),
        json={
            "review_id": str(uuid4()),
            "verification_id": str(uuid4()),
            "expected_target_head_sha": "a" * 40,
        },
    )
    assert response.status_code == 404
    assert response.json()["error_code"] == "NOT_FOUND"


@pytest.mark.parametrize(
    "writer,journal,fence,outcome,descendant,expected",
    [
        ("ACTIVE", True, True, "APPLIED", True, "WAITING_FENCE"),
        ("UNKNOWN", True, True, "NOT_APPLIED", False, "WAITING_FENCE"),
        ("FENCED", False, True, "NOT_APPLIED", False, "WAITING_OPERATOR"),
        ("FENCED", True, False, "NOT_APPLIED", False, "WAITING_OPERATOR"),
        ("FENCED", True, True, "NOT_APPLIED", False, "ABORTED"),
        ("FENCED", True, True, "APPLIED", False, "WAITING_OPERATOR"),
        ("FENCED", True, True, "APPLIED", True, "COMMITTED"),
    ],
)
def test_recovery_needs_operation_bound_evidence(writer, journal, fence, outcome, descendant, expected):
    from types import SimpleNamespace
    from crewloom_core.db.merges import recovery_resolution

    receipt = SimpleNamespace(
        writer_state=writer,
        operation_outcome=outcome,
        observed_target_head_sha="b" * 40,
        candidate_commit_sha="c" * 40,
        candidate_is_ancestor=descendant,
    )
    assert recovery_resolution(receipt, journal, fence) == expected


@pytest.fixture
def merge_case(api, verified_run, approved_review, pool_id, monkeypatch):
    from datetime import datetime, timezone

    review_id = approved_review["review_id"]
    stamp = approved_review["original_verification_stamp"]
    repo = verified_run["repo"]
    grants = verified_run["grants"] | {
        name: {
            "key": "test-" + name,
            "capabilities": caps,
            "pool_ids": [pool_id],
            "repository_ids": [repo],
            "resource_ids": ids,
        }
        for name, caps, ids in [
            ("writer", ["integration-write", "integration-read"], [review_id]),
            ("other", ["integration-write", "integration-read"], []),
            ("journal", ["recovery-evidence"], [review_id]),
        ]
    }
    configure_grants(monkeypatch, grants)
    headers = verified_run["headers"]
    ok(
        api(
            "POST",
            f"/repositories/{repo}/probe-result",
            {"object_format": "sha1", "state": "READY", "capabilities": ["VERIFICATION", "REF_CAS", "FENCE"]},
            headers=headers("adapter"),
        )
    )
    payload = {
        "review_id": review_id,
        "verification_id": stamp["verification_id"],
        "expected_target_head_sha": stamp["expected_target_head_sha"],
    }
    prepared = ok(api("POST", "/merge-operations/prepare", payload, reviewer=True), 201)
    path = "/merge-operations/" + prepared["operation_id"]

    def receipt(outcome):
        keys = (
            "operation_id",
            "repository_id",
            "target_branch",
            "candidate_commit_sha",
            "expected_target_head_sha",
            "fence_token",
        )
        data = {key: prepared[key] for key in keys} | {
            "observed_target_head_sha": stamp["candidate_commit_sha"] if outcome == "APPLIED" else "d" * 40,
            "writer_state": "FENCED",
            "operation_outcome": outcome,
            "candidate_is_ancestor": False,
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "connector_receipt_id": str(uuid4()),
        }
        return data | {
            "evidence_artifact_id": verified_run["register"]("EVIDENCE", stamp["candidate_commit_sha"], data)
        }

    return prepared, path, headers, payload, receipt


def test_prepare_start_finalize_and_audit_replay(api, merge_case, database_url):
    import psycopg

    op, path, headers, payload, make_receipt = merge_case
    assert "contract" in op["blocked_node_ids"]
    assert (
        api("POST", "/merge-operations/prepare", payload, reviewer=True).json()["error_code"]
        == "INTEGRATION_BUSY"
    )
    assert api("POST", path + "/start", headers=headers("other")).status_code in (403, 404)
    assert api("POST", path + "/start").status_code == 403
    started = ok(api("POST", path + "/start", headers=headers("writer", "start")))
    assert started["state"] == "EXECUTING"
    receipt = make_receipt("APPLIED")
    data = {
        "fence_token": op["fence_token"],
        "result": "COMMITTED",
        "executor_receipt_id": receipt["connector_receipt_id"],
        "observed_target_head_sha": receipt["observed_target_head_sha"],
        "receipt": receipt,
    }
    assert (
        api(
            "POST",
            path + "/finalize",
            data | {"receipt": receipt | {"target_branch": "other"}},
            headers=headers("writer"),
        ).json()["error_code"]
        == "RESULT_CONFLICT"
    )
    committed = ok(api("POST", path + "/finalize", data, headers=headers("writer")))
    assert committed["state"] == "COMMITTED" and committed["blocked_node_ids"] == []
    assert ok(api("POST", path + "/finalize", data, headers=headers("writer"))) == committed
    assert ok(api("POST", path + "/start", headers=headers("writer", "start"))) == started
    assert (
        api(
            "POST",
            path + "/finalize",
            data | {"receipt": receipt | {"candidate_is_ancestor": True}},
            headers=headers("writer"),
        ).json()["error_code"]
        == "RESULT_CONFLICT"
    )
    with psycopg.connect(database_url) as db:
        assert db.execute(
            "SELECT lifecycle FROM core.tasks t JOIN core.merge_operations m USING(pool_id,task_node_id) WHERE operation_id=%s",
            (op["operation_id"],),
        ).fetchone() == ("DONE",)


def test_expired_reservation_kept_and_cancelled(api, merge_case, database_url):
    import psycopg

    op, path, headers, payload, _ = merge_case
    with psycopg.connect(database_url) as db:
        db.execute(
            "UPDATE core.merge_operations SET reservation_deadline=now() WHERE operation_id=%s",
            (op["operation_id"],),
        )
    assert (
        api("POST", path + "/start", headers=headers("writer")).json()["error_code"]
        == "RESERVATION_DEADLINE_EXCEEDED"
    )
    assert ok(api("GET", path))["state"] == "PREPARED"
    cancelled = ok(
        api("POST", path + "/cancel", {"reason": "Deadline passed"}, headers=headers("writer", "cancel"))
    )
    assert cancelled["state"] == "ABORTED"
    assert (
        ok(api("POST", path + "/cancel", {"reason": "Deadline passed"}, headers=headers("writer", "cancel")))
        == cancelled
    )
    fresh = ok(api("POST", "/merge-operations/prepare", payload, reviewer=True), 201)
    assert fresh["fence_token"] > op["fence_token"]


@pytest.mark.parametrize(("outcome", "terminal"), [("APPLIED", "COMMITTED"), ("NOT_APPLIED", "ABORTED")])
def test_finalize_needs_evidence_for_this_write_attempt(api, verified_run, merge_case, outcome, terminal):
    op, path, headers, _, make_receipt = merge_case
    ok(api("POST", path + "/start", headers=headers("writer")))
    receipt = make_receipt(outcome)
    payload = {
        "fence_token": op["fence_token"],
        "result": terminal,
        "executor_receipt_id": receipt["connector_receipt_id"],
        "observed_target_head_sha": receipt["observed_target_head_sha"],
    }

    def artifact(content):
        return verified_run["register"]("EVIDENCE", op["candidate_commit_sha"], content)

    wrong = receipt | {"evidence_artifact_id": artifact(receipt | {"operation_id": str(uuid4())})}
    assert (
        api("POST", path + "/finalize", payload | {"receipt": wrong}, headers=headers("writer")).status_code
        == 409
    )
    if outcome == "NOT_APPLIED":
        assert (
            api(
                "POST", path + "/finalize", payload | {"receipt": receipt}, headers=headers("writer")
            ).status_code
            == 409
        )
        fence_id = artifact(receipt | {"writer_state": "FENCED"})
        journal = artifact(receipt | {"fence_evidence_artifact_id": fence_id})
        receipt = receipt | {"evidence_artifact_id": journal}
    assert ok(api("GET", path))["state"] == "EXECUTING"
    actual = ok(api("POST", path + "/finalize", payload | {"receipt": receipt}, headers=headers("writer")))
    assert actual["state"] == terminal
    if terminal == "ABORTED":
        review = ok(api("GET", "/reviews/" + op["review_id"]))
        assert review["approval_valid"] and not review["integration_ready"]
        assert "FRESH_VERIFICATION_REQUIRED" in review["invalidation_reasons"]


def test_uncertain_write_needs_both_bound_journal_and_fence(api, verified_run, merge_case):
    op, path, headers, payload, make_receipt = merge_case
    ok(api("POST", path + "/start", headers=headers("writer")))
    recovery = ok(
        api("POST", path + "/recoveries", {"action": "RESUME", "reason": "Writer disconnected"}), 201
    )
    evidence = "/recoveries/" + recovery["recovery_id"] + "/evidence"
    receipt = make_receipt("NOT_APPLIED") | {"journal_verified": True, "fence_verified": True}
    assert api("POST", evidence, receipt, headers=headers("writer")).status_code == 403
    waiting = ok(api("POST", evidence, receipt, headers=headers("journal")))
    assert waiting["state"] == "WAITING_OPERATOR" and not waiting["reservation_released"]
    assert (
        api("POST", "/merge-operations/prepare", payload, reviewer=True).json()["error_code"]
        == "INTEGRATION_BUSY"
    )
    good = make_receipt("NOT_APPLIED")
    fence = verified_run["register"]("EVIDENCE", op["candidate_commit_sha"], good)
    resolved = ok(
        api(
            "POST",
            evidence,
            good | {"journal_verified": True, "fence_verified": True, "fence_evidence_artifact_id": fence},
            headers=headers("journal"),
        )
    )
    assert resolved["merge_outcome"] == "ABORTED" and resolved["reservation_released"]
    assert ok(api("GET", path))["state"] == "ABORTED"
    assert api("POST", "/merge-operations/prepare", payload, reviewer=True).status_code == 409


def test_concurrent_start_cancel_has_one_winner(api, merge_case):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    _, path, headers, _, _ = merge_case
    ready = Barrier(2)

    def submit(action):
        ready.wait(timeout=5)
        body = {"reason": "Racing cancellation"} if action == "cancel" else None
        return api("POST", path + "/" + action, body, headers=headers("writer"))

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, ["start", "cancel"]))
    assert sorted(result.status_code for result in results) == [200, 409]
    state = ok(api("GET", path))["state"]
    assert state == next(r.json()["state"] for r in results if r.status_code == 200)


def test_first_start_rechecks_new_target_observation_and_releases(api, merge_case):
    op, path, headers, _, _ = merge_case
    ok(
        api(
            "POST",
            f"/repositories/{op['repository_id']}/probe-result",
            {
                "object_format": "sha1",
                "state": "READY",
                "capabilities": ["VERIFICATION", "REF_CAS", "FENCE"],
                "observed_head_sha": "f" * 40,
            },
            headers=headers("adapter"),
        )
    )
    review = ok(api("GET", "/reviews/" + op["review_id"]))
    assert review["approval_valid"] and not review["integration_ready"]
    assert "TARGET_MOVED" in review["invalidation_reasons"]
    failed = api("POST", path + "/start", headers=headers("writer", "first-start"))
    assert failed.status_code == 409 and failed.json()["error_code"] == "TARGET_MOVED"
    assert ok(api("GET", path))["state"] == "ABORTED"
    assert api("POST", path + "/start", headers=headers("writer", "first-start")).json() == failed.json()


def test_contradictory_terminal_journals_keep_branch_reserved(api, merge_case, verified_run):
    op, path, headers, _, make_receipt = merge_case
    ok(api("POST", path + "/start", headers=headers("writer")))
    recovery = ok(
        api("POST", path + "/recoveries", {"action": "RECONCILE", "reason": "Writer disconnected"}), 201
    )
    evidence = "/recoveries/" + recovery["recovery_id"] + "/evidence"
    first = make_receipt("NOT_APPLIED") | {"journal_verified": True}
    assert ok(api("POST", evidence, first, headers=headers("journal")))["state"] == "WAITING_OPERATOR"
    conflicting = make_receipt("APPLIED") | {"journal_verified": True}
    assert ok(api("POST", evidence, conflicting, headers=headers("journal")))["state"] == "WAITING_OPERATOR"
    assert ok(api("GET", path))["state"] == "RECONCILING"


def test_recovery_proves_candidate_is_ancestor_of_later_head(api, merge_case, verified_run):
    op, path, headers, _, make_receipt = merge_case
    ok(api("POST", path + "/start", headers=headers("writer")))
    rec = ok(
        api("POST", path + "/recoveries", {"action": "RECONCILE", "reason": "Confirm completed CAS"}), 201
    )
    receipt = make_receipt("APPLIED") | {"observed_target_head_sha": "d" * 40, "candidate_is_ancestor": True}
    receipt["evidence_artifact_id"] = verified_run["register"](
        "EVIDENCE", op["candidate_commit_sha"], receipt
    )
    resolved = ok(
        api(
            "POST",
            "/recoveries/" + rec["recovery_id"] + "/evidence",
            receipt | {"journal_verified": True},
            headers=headers("journal"),
        )
    )
    assert resolved["merge_outcome"] == "COMMITTED" and resolved["observed_head_sha"] == "d" * 40
    assert resolved["reservation_released"] and ok(api("GET", path))["state"] == "COMMITTED"
