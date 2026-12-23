"""Pool deletion through its administrative and service entry points."""

from datetime import datetime, timedelta, timezone
import json
import os
from urllib.parse import quote
from uuid import uuid4

import psycopg
import pytest

from .phase_b import ok, service_headers
from . import service_scopes
from .test_knowledge import api as knowledge_api, decision, node, suggest
from .test_merge_operations import merge_case
from crewloom_core.worker import jobs


@pytest.fixture
def deletion(client, pool_id, pool_body, actor_headers, database_url, monkeypatch):
    service_scopes.assign(pool_id, "phase-b:drain")
    base = f"/internal/v1/pools/{pool_id}"

    def create(*, days=2, key="request-deletion", headers=None, **changes):
        with psycopg.connect(database_url) as db:
            revision, = db.execute(
                "SELECT pool_revision FROM core.knowledge_pools WHERE pool_id=%s", (pool_id,)
            ).fetchone()
        body = dict(expected_pool_revision=revision, confirmation_project_id=pool_body["project_id"],
                    retention_days=days, reason="Project archived") | changes
        return client.post(base + "/deletions", headers=headers or actor_headers(key=key), json=body)

    def evidence(did, stage, *, receipt=None, when=None, headers=None):
        coordinator = os.environ.get("CREWLOOM_TEST_COORDINATOR_DATABASE_URL")
        if not coordinator:
            pytest.skip("Set CREWLOOM_TEST_COORDINATOR_DATABASE_URL for authenticated deletion evidence tests")
        monkeypatch.setenv("CORE_DELETION_COORDINATOR_DATABASE_URL", coordinator)
        grants = json.loads(os.environ.get("CORE_PHASE_B_CREDENTIALS", "{}"))
        grants["drain"] = dict(key="test-drain", capabilities=["deletion-coordinator"], pool_ids=[pool_id])
        monkeypatch.setenv("CORE_PHASE_B_CREDENTIALS", json.dumps(grants))
        return client.post(base + f"/deletions/{did}/evidence", headers=headers or service_headers("drain"),
                           json=dict(stage=stage, receipt_id=receipt or stage,
                                     observed_at=(when or datetime.now(timezone.utc)).isoformat()))

    return base, create, evidence


def test_admin_request_checks_revision_and_project_before_stopping_writes(
    deletion, client, actor_headers, provisioning_headers, sync_headers,
):
    base, create, _ = deletion
    ok(client.post(base + "/actors/sync", headers=sync_headers(), json={
        "membership_revision": 1, "actor": {"user_id": "review", "display_name": "Review", "role": "REVIEWER"}
    }))
    assert create(headers=actor_headers("review", "REVIEWER")).status_code == 403
    assert create(headers=provisioning_headers).status_code == 403
    assert create(expected_pool_revision=1).json()["error_code"] == "REVISION_CONFLICT"
    assert create(confirmation_project_id="wrong").status_code in (409, 422)
    cursor = ok(client.get(base + "/events/visible", headers=actor_headers()))["next_cursor"]
    initial = ok(create(), 202)
    assert initial["state"] == "DRAINING"
    assert ok(create(expected_pool_revision=2), 202) == initial
    assert create(key="another-request").json()["error_code"] == "POOL_DELETING"
    updates = ok(client.get(base + "/events/visible", params={"cursor": cursor}, headers=actor_headers()))
    assert [event["subject_id"] for event in updates["events"] if event["topic"] == "POOL"] == [initial["deletion_id"]]
    assert client.put(base + "/policy", headers=actor_headers(), json={
        "expected_revision": 1, "policy": {}, "review_reuse": "NEVER"
    }).json()["error_code"] == "POOL_DELETING"


def test_lookup_survives_revocation_and_body_compaction(
    deletion, database_url, client, pool_id, pool_body, actor_headers, provisioning_headers, sync_headers,
):
    base, create, _ = deletion
    key = "request/deletion"
    did = ok(create(key=key), 202)["deletion_id"]
    q = {name: pool_body[name] for name in ("org_id", "project_id")} | {"pool_id": pool_id}
    path = "/internal/v1/deletions/by-key/" + quote(key, safe="")
    metadata_path = base + "/idempotency-records/" + quote(key, safe="")
    metadata_query = dict(method="POST", canonical_path=base + "/deletions")
    metadata = ok(client.get(metadata_path, params=metadata_query, headers=actor_headers()))
    assert metadata["result_resource_id"] == did
    ok(client.post(base + "/actors/sync", headers=sync_headers(), json={
        "membership_revision": 2, "actor": {"user_id": "member-1", "display_name": "Former",
                                          "role": "OWNER", "is_active": False}
    }))
    with psycopg.connect(database_url) as db:
        db.execute("UPDATE core.idempotency_records SET response_body=NULL WHERE scope_key=%s", (pool_id,))
    assert ok(client.get(path, params=q, headers=provisioning_headers)) == {"deletion_id": did, "state": "DRAINING"}
    absent = client.get(path + "-missing", params=q, headers=provisioning_headers)
    assert absent.status_code == 404
    for hidden in (q | {"pool_id": str(uuid4())}, q | {"project_id": "unrelated"}, q | {"org_id": "unrelated"}):
        assert client.get(path, params=hidden, headers=provisioning_headers).json() == absent.json()
    assert client.get(metadata_path, params=metadata_query, headers=actor_headers()).json() == absent.json()


def test_stage_receipts_and_retention_deadline(deletion, client, pool_id, database_url, actor_headers):
    base, create, evidence = deletion
    did = ok(create(), 202)["deletion_id"]
    path = base + f"/deletions/{did}"
    assert evidence(did, "DRAINED", headers=actor_headers()).status_code == 403
    assert evidence(did, "ARTIFACTS_PURGED").status_code == 409
    with psycopg.connect(database_url) as db:
        assert db.execute("SELECT retain_until FROM core.pool_deletions WHERE pool_id=%s", (pool_id,)).fetchone() == (None,)
    observed = datetime.now(timezone.utc)
    retained = ok(evidence(did, "DRAINED", when=observed))
    assert retained["state"] == "RETENTION"
    assert "retain" in retained["next_action"].lower() or "retention" in retained["next_action"].lower()
    assert ok(evidence(did, "DRAINED", when=observed)) == retained
    assert evidence(did, "DRAINED").json()["error_code"] == "RESULT_CONFLICT"
    assert evidence(did, "ARTIFACTS_PURGED", receipt="DRAINED").json()["error_code"] == "RESULT_CONFLICT"
    assert evidence(did, "ARTIFACTS_PURGED").status_code == 409
    ok(client.get(base + "/nodes", headers=actor_headers()))
    with psycopg.connect(database_url) as db:
        until, receipts = db.execute(
            "SELECT retain_until,external_evidence FROM core.pool_deletions WHERE pool_id=%s", (pool_id,)
        ).fetchone()
        assert datetime.now(timezone.utc) + timedelta(days=1, hours=23) < until
        assert receipts["DRAINED"]["principal"] == "drain"
    assert ok(client.get(path, headers=actor_headers()))["state"] == "RETENTION"


def test_same_receipt_survives_compacted_evidence_response(deletion, database_url, pool_id):
    _, create, evidence = deletion
    did = ok(create(days=0), 202)["deletion_id"]
    first = datetime.now(timezone.utc)
    headers = service_headers("drain", key="lost-drain-response")
    ok(evidence(did, "DRAINED", when=first, headers=headers))
    current = ok(evidence(did, "ARTIFACTS_PURGED"))
    with psycopg.connect(database_url) as db:
        db.execute("""
            UPDATE core.idempotency_records SET response_body=NULL
            WHERE scope_key=%s AND idempotency_key='lost-drain-response'
        """, (pool_id,))
    assert ok(evidence(did, "DRAINED", when=first, headers=headers)) == current
    assert evidence(did, "DRAINED", headers=headers).json()["error_code"] == "RESULT_CONFLICT"


def test_retention_duration_is_validated_before_deletion_is_accepted(deletion):
    _, create, evidence = deletion
    # Too large for a PostgreSQL timestamp, though it still fits its integer column.
    assert create(days=500_000_000).status_code == 422
    # A representable PostgreSQL timestamp beyond the range of Python's datetime.
    did = ok(create(days=4_000_000), 202)["deletion_id"]
    assert ok(evidence(did, "DRAINED"))["state"] == "RETENTION"


def test_zero_retention_waits_for_separate_artifact_attestation(deletion, client, actor_headers):
    base, create, evidence = deletion
    did = ok(create(days=0), 202)["deletion_id"]
    path = base + f"/deletions/{did}"
    observed = datetime.now(timezone.utc)
    ok(evidence(did, "DRAINED", when=observed))
    assert ok(client.get(path, headers=actor_headers()))["state"] == "PURGING"
    assert client.get(base + "/nodes", headers=actor_headers()).status_code == 409
    assert evidence(did, "ARTIFACTS_PURGED", when=observed).status_code == 409
    accepted = ok(evidence(did, "ARTIFACTS_PURGED"))
    assert accepted["state"] == "PURGING"
    assert ok(evidence(did, "DRAINED", when=observed)) == accepted


def test_active_merge_requires_recovery_and_new_retry(
    api, merge_case, deletion, client, pool_id, actor_headers, database_url,
):
    prepared, operation, headers, _, _ = merge_case
    base, create, evidence = deletion
    request = ok(create(days=0), 202)
    did = request["deletion_id"]
    assert request["state"] == "WAITING_RECOVERY"
    assert request["blocking_operation_ids"] == [prepared["operation_id"]]
    assert api("POST", operation + "/start", headers=headers("writer")).json()["error_code"] == "POOL_DELETING"
    assert ok(evidence(did, "DRAINED"))["state"] == "WAITING_RECOVERY"
    with psycopg.connect(database_url) as db:
        assert db.execute("SELECT retain_until IS NULL FROM core.pool_deletions WHERE pool_id=%s", (pool_id,)).fetchone()[0]
    ok(api("POST", operation + "/cancel", {"reason": "drain"}, headers=headers("writer")))
    retry = ok(client.post(base + f"/deletions/{did}/retry", headers=actor_headers()))
    assert retry["blocking_operation_ids"] == []
    assert retry["state"] == "PURGING"


def test_running_result_is_retained_without_qualifying_for_a_stamp(api, run_setup, deletion, database_url):
    _, create, _ = deletion
    run = run_setup["run"]
    path = run_setup["path"]
    sha = run_setup["binding"]["candidate_commit_sha"]
    control = run_setup["headers"]("control")
    ok(api("POST", path + "/start", dict(runner_principal="control", candidate_commit_sha=sha,
                                          started_at=datetime.now(timezone.utc).isoformat()), headers=control))
    assert ok(create(), 202)["state"] == "WAITING_RECOVERY"
    result = dict(run_id=run["run_id"], candidate_commit_sha=sha, context_pack_id=run["request"]["context_pack_id"],
                  binding_manifest_hash=run["binding_manifest_hash"], plan_hash=run["plan_hash"],
                  executed=True, clean_checkout=True, exit_code=0, completed_at=datetime.now(timezone.utc).isoformat(),
                  checks=[dict(check_id="auto", outcome="PASSED", evidence_artifact_id=run_setup["register"]("EVIDENCE", sha))],
                  log_artifact_id=run_setup["register"]("TEST_LOG", sha),
                  check_environment_records=[dict(check_id="auto", test_suite_version=run_setup["suite"]["suite_version_id"],
                                                  environment_digest="a" * 64)])
    assert ok(api("PUT", path + "/result", result, headers=control))["status"] == "CANCELLED"
    with psycopg.connect(database_url) as db:
        assert db.execute("SELECT count(*) FROM core.verification_results WHERE run_id=%s", (run["run_id"],)).fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM core.verification_records WHERE run_id=%s", (run["run_id"],)).fetchone()[0] == 0


def test_draining_worker_lease_cannot_be_reclaimed(deletion, client, actor_headers, database_url, pool_id):
    base, create, evidence = deletion
    with psycopg.connect(database_url, autocommit=True) as db:
        job, = db.execute("""
            INSERT INTO core.derived_jobs(pool_id,kind,input_fingerprint,payload,state,requested_by,membership_revision)
            VALUES (%s,'INDEX','drain-test','{}','QUEUED','member-1',1) RETURNING job_id
        """, (pool_id,)).fetchone()
        assert jobs.claim(db, pool_id=pool_id)["job_id"] == job
        waiting = ok(create(days=0), 202)
        assert waiting["state"] == "WAITING_RECOVERY"
        did = waiting["deletion_id"]
        assert ok(evidence(did, "DRAINED"))["state"] == "WAITING_RECOVERY"
        db.execute("UPDATE core.derived_jobs SET locked_until=now()-interval '1 second' WHERE job_id=%s", (job,))
        assert jobs.claim(db, pool_id=pool_id) is None
        assert ok(client.post(base + f"/deletions/{did}/retry", headers=actor_headers()))["state"] == "PURGING"
        assert db.execute("SELECT state,claim_token FROM core.derived_jobs WHERE job_id=%s", (job,)).fetchone() == ("FAILED", None)


@pytest.mark.parametrize("delete_source", [True, False])
def test_unstarted_shared_delivery_is_cancelled_and_other_pool_keeps_its_copy(
    deletion, client, pool_body, pool_id, provisioning_headers, database_url, knowledge_api,
    delete_source,
):
    _, create, _ = deletion
    destination = ok(client.post("/internal/v1/pools", json=pool_body | {"project_id": "destination"},
                                 headers=provisioning_headers | {"Idempotency-Key": "destination"}), 201)["pool_id"]
    node(knowledge_api, "guide", "original")
    imported = ok(knowledge_api("POST", "/imports", {
        "source_kind": "ORG_SHARED", "source_reference": f"{pool_id}/guide", "source_revision": "1",
        "requested_node_prefix": "copy-",
    }, pool=destination), 202)
    grant = imported["proposal_ids"][0]
    ok(decision(knowledge_api, grant, 0, pool=destination))
    change = suggest(knowledge_api, "guide", "new version")
    ok(decision(knowledge_api, change["proposal_id"], 1))
    with psycopg.connect(database_url, autocommit=True) as db:
        query = "SELECT state FROM core.shared_update_deliveries WHERE grant_id=%s AND source_revision=2"
        assert db.execute(query, (grant,)).fetchone() == ("PENDING",)
        if delete_source:
            ok(create(), 202)
        else:
            revision, = db.execute("SELECT pool_revision FROM core.knowledge_pools WHERE pool_id=%s", (destination,)).fetchone()
            ok(knowledge_api("POST", "/deletions", dict(expected_pool_revision=revision,
                confirmation_project_id="destination", retention_days=1, reason="Remove destination"), pool=destination), 202)
            change = suggest(knowledge_api, "guide", "later version", revision=2)
            ok(decision(knowledge_api, change["proposal_id"], 2))
            assert db.execute("SELECT state FROM core.shared_update_deliveries WHERE grant_id=%s AND source_revision=3", (grant,)).fetchone() is None
        assert db.execute(query, (grant,)).fetchone() == ("SKIPPED",)
    if delete_source:
        assert ok(knowledge_api("GET", "/nodes/copy-guide", pool=destination))["content"]["title"] == "original"


def test_tombstone_lookup_and_replay_through_scoped_services(
    deletion, client, pool_body, pool_id, actor_headers, provisioning_headers, monkeypatch, database_url,
):
    base, create, evidence = deletion
    runtime = os.environ.get("CREWLOOM_TEST_RUNTIME_DATABASE_URL")
    purger = os.environ.get("CREWLOOM_TEST_PURGER_DATABASE_URL")
    if not runtime or not purger:
        pytest.skip("Restricted PostgreSQL roles are required")
    monkeypatch.setenv("CORE_DATABASE_URL", runtime)
    body = dict(expected_pool_revision=1, confirmation_project_id=pool_body["project_id"], retention_days=0,
                reason="Project archived")
    headers = actor_headers(key="request-deletion")
    created = ok(client.post(f"/internal/v1/pools/{pool_id.upper()}/deletions", json=body, headers=headers), 202)
    assert ok(create(days=0, expected_pool_revision=1), 202) == created
    did = created["deletion_id"]
    path = base + f"/deletions/{did}"
    ok(evidence(did, "DRAINED"))
    observed = datetime.now(timezone.utc)
    ok(evidence(did, "ARTIFACTS_PURGED", when=observed))
    with psycopg.connect(purger) as db:
        assert db.execute("SELECT core.purge_pool(%s,%s)", (pool_id, did)).fetchone() == ("DELETED",)
    assert client.get(path, headers=actor_headers()).status_code == 404
    assert ok(client.get(path, headers=provisioning_headers))["state"] == "DELETED"
    assert ok(client.get(path, headers=service_headers("drain")))["state"] == "DELETED"
    assert ok(evidence(did, "ARTIFACTS_PURGED", when=observed))["state"] == "DELETED"
    q = dict(org_id=pool_body["org_id"], project_id=pool_body["project_id"], pool_id=pool_id)
    assert ok(client.get("/internal/v1/deletions/by-key/request-deletion",
                         params=q, headers=provisioning_headers)) == {"deletion_id": did, "state": "DELETED"}
    for key in (provisioning_headers["Idempotency-Key"], "new"):
        rejected = client.post("/internal/v1/pools", json=pool_body, headers=provisioning_headers | {"Idempotency-Key": key})
        assert rejected.json()["error_code"] == "POOL_DELETING"
    with psycopg.connect(database_url) as db:
        assert db.execute("SELECT response_body FROM core.idempotency_records WHERE scope_key=%s", (pool_id,)).fetchall() == [(None,)]
