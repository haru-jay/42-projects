import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from time import monotonic, sleep
from uuid import UUID

import psycopg
import pytest
from psycopg import sql

from .phase_b import configure_grants, ok
from . import service_scopes
from .test_rag import config


@pytest.mark.parametrize(("path", "field", "purpose"), [
    ("/drift-analyses", "analysis_id", "ANALYSIS"),
    ("/verification-runs", "run_id", "DEVELOPMENT"),
])
def test_create_reply_loss_preserves_direct_result_through_compaction(
    api, client, pool_id, run_setup, database_url, lost_reply, actor_headers, sync_headers, path, field, purpose
):
    key = "lost-create"
    canonical = f"/internal/v1/pools/{pool_id}{path}"
    pack_request = {"task_node_id": "task", "pack_purpose": purpose}
    if purpose == "DEVELOPMENT":
        pack_request["session_id"] = "receipt"
    pack = ok(api("POST", "/context-packs/compile", pack_request, reviewer=True), 201)
    if purpose == "ANALYSIS":
        ok(config(api))
        body = {"task_node_id": "task", "code_snapshot": {
            "repository_id": run_setup["repo"], "context_pack_id": pack["pack_id"],
            "base_commit_sha": "a" * 40, "head_commit_sha": "b" * 40, "modified_files": [],
        }}
    else:
        body = run_setup["request"] | {"context_pack_id": pack["pack_id"]}

    def create():
        with lost_reply():
            client.post(f"/internal/v1/pools/{pool_id.upper()}{path}", json=body,
                        headers=actor_headers("reviewer", "REVIEWER", key=key))

    def lookup(lookup_key=key, method="POST", lookup_path=canonical, reviewer=True, headers=None):
        return api("GET", f"/idempotency-records/{lookup_key}?method={method}&canonical_path={lookup_path}",
                   reviewer=reviewer, headers=headers)

    # This pool's create must supply the ID before the legacy response-parsing trigger runs.
    guard = sql.Identifier("check_create_" + UUID(pool_id).hex)
    with psycopg.connect(database_url, autocommit=True) as db:
        db.execute(sql.SQL("""
            CREATE TRIGGER {} BEFORE INSERT ON core.idempotency_records FOR EACH ROW
            WHEN (NEW.scope_key={} AND NEW.idempotency_key={} AND NEW.result_resource_id IS NULL)
            EXECUTE FUNCTION core.reject_fact_mutation()
        """).format(guard, sql.Literal(pool_id), sql.Literal(key)))
        try:
            with ThreadPoolExecutor(1) as worker:
                with db.transaction():
                    db.execute("SELECT 1 FROM core.knowledge_pools WHERE pool_id=%s FOR UPDATE", (pool_id,))
                    future = worker.submit(create)
                    timeout = monotonic() + 10
                    while not db.execute("""
                        SELECT EXISTS (SELECT FROM pg_locks WHERE NOT granted AND locktype='transactionid'
                                       AND transactionid=pg_current_xact_id()::text::xid)
                    """).fetchone()[0]:
                        if future.done():
                            future.result()
                        assert monotonic() < timeout, "Create did not reach the database lock"
                        sleep(0.01)
                    released_at, = db.execute("SELECT clock_timestamp()").fetchone()
                future.result(timeout=10)
        finally:
            db.execute(sql.SQL("DROP TRIGGER {} ON core.idempotency_records").format(guard))

    record = ok(lookup())
    result_id = record["result_resource_id"]
    completed = datetime.fromisoformat(record["completed_at"])
    assert completed >= released_at
    assert datetime.fromisoformat(record["full_response_expires_at"]) >= completed + timedelta(days=30)
    assert datetime.fromisoformat(record["minimal_record_expires_at"]) >= completed + timedelta(days=90)
    assert (record["status"], record["full_response_available"]) == ("COMPLETED", True)
    assert ok(api("GET", f"{path}/{result_id}", reviewer=True))[field] == result_id
    assert ok(api("POST", path, body, key=key, reviewer=True), 202)[field] == result_id
    # Older versions persisted the UUID exactly as the caller spelled it.
    legacy_path = f"/internal/v1/pools/{UUID(pool_id).hex.upper()}{path}"
    with psycopg.connect(database_url) as db:
        assert db.execute("""
            UPDATE core.idempotency_records SET canonical_path=%s
             WHERE scope_key=%s AND idempotency_key=%s AND canonical_path=%s
        """, (legacy_path, pool_id, key, canonical)).rowcount == 1
    assert ok(lookup(lookup_path=legacy_path)) == record
    assert ok(lookup()) == record
    assert ok(api("POST", path, body, key=key, reviewer=True), 202)[field] == result_id
    absent = lookup("missing")
    for denied in (lookup(method="PUT"), lookup(lookup_path=canonical + "/start"), lookup(reviewer=False)):
        assert denied.status_code == absent.status_code == 404
        assert denied.json() == absent.json()

    def age_and_compact(days):
        with psycopg.connect(database_url) as db:
            db.execute("""
                UPDATE core.idempotency_records SET created_at=created_at-age, completed_at=completed_at-age,
                       full_response_expires_at=full_response_expires_at-age,
                       minimal_record_expires_at=minimal_record_expires_at-age
                FROM (SELECT %s * interval '24 hours' AS age) elapsed WHERE scope_key=%s AND idempotency_key=%s
            """, (days, pool_id, key))
            return db.execute("""
                UPDATE core.idempotency_records SET response_body=NULL WHERE scope_key=%s AND idempotency_key=%s
                  AND response_body IS NOT NULL AND full_response_expires_at <= clock_timestamp()
            """, (pool_id, key)).rowcount

    assert age_and_compact(29) == 0
    assert ok(lookup())["full_response_available"] is True
    assert age_and_compact(60) == 1  # Day 89 is inside the minimum lookup window.
    compacted = ok(lookup())
    assert (compacted["status"], compacted["result_resource_id"], compacted["full_response_available"]) == (
        "COMPLETED", result_id, False
    )
    assert ok(api("GET", f"{path}/{result_id}", reviewer=True))[field] == result_id
    assert api("POST", path, body, key=key, reviewer=True).status_code == 409
    ok(api("POST", "/actors/sync", {
        "membership_revision": 2, "actor": {"user_id": "reviewer", "display_name": "R", "role": "GUEST"},
    }, headers=sync_headers()))
    reader = actor_headers("reviewer", "GUEST", revision=2)
    assert ok(api("GET", f"{path}/{result_id}", headers=reader))[field] == result_id
    assert ok(lookup(headers=reader)) == compacted
    assert api("POST", path, body, headers=reader).status_code == 403
    ok(api("PATCH", "/nodes/contract/access", {"expected_min_role": "GUEST", "min_role": "OWNER"}))
    denied, missing = lookup(headers=reader), lookup("missing", headers=reader)
    assert denied.status_code == missing.status_code == 404 and denied.json() == missing.json()


def test_run_receipt_remains_readable_while_draining(api, pool_id, run_setup, database_url):
    from .test_purger import request_deletion

    body = run_setup["request"]
    run_id = ok(api("POST", "/verification-runs", body, key="draining-run"), 202)["run_id"]
    request_deletion(database_url, pool_id)
    ok(api("GET", f"/verification-runs/{run_id}"))
    query = f"?method=POST&canonical_path=/internal/v1/pools/{pool_id}/verification-runs"
    assert ok(api("GET", "/idempotency-records/draining-run" + query))["result_resource_id"] == run_id
    assert api("GET", "/idempotency-records/draining-run" + query, reviewer=True).status_code == 404


def test_lookup_survives_compaction_and_hides_other_principals(
    api, suite_definition, client, actor_headers, pool_id, database_url
):
    base = f"/internal/v1/pools/{pool_id}"
    suite = ok(api("POST", "/test-suites", suite_definition, key="lost"), 201)
    params = {"method": "POST", "canonical_path": base + "/test-suites"}

    def lookup(key="lost", **kwargs):
        return client.get(
            base + "/idempotency-records/" + key,
            params=params,
            headers=kwargs.get("headers", actor_headers()),
        )

    record = ok(lookup())
    assert record["result_resource_id"] == suite["suite_version_id"]
    assert record["full_response_available"] is True
    assert "response_body" not in record
    assert lookup(headers=actor_headers("reviewer", "REVIEWER")).json() == lookup("absent").json()
    with psycopg.connect(database_url) as db:
        db.execute(
            """UPDATE core.idempotency_records SET completed_at=completed_at-interval '31 days', full_response_expires_at=full_response_expires_at-interval '31 days'
                   WHERE scope_key=%s AND idempotency_key='lost'""",
            (pool_id,),
        )
    # A body retained beyond the guarantee can still be replayed.
    assert ok(lookup())["full_response_available"] is True
    with psycopg.connect(database_url) as db:
        db.execute(
            """UPDATE core.idempotency_records SET response_body=NULL
                   WHERE scope_key=%s AND idempotency_key='lost'""",
            (pool_id,),
        )
    compact = ok(lookup())
    assert compact["result_resource_id"] == record["result_resource_id"]
    assert compact["full_response_available"] is False
    for forged in (
        base + "/verification-runs",
        base.replace(pool_id, "00000000-0000-0000-0000-000000000000") + "/test-suites",
        base + "/test-suites?other=1",
    ):
        denied = client.get(
            base + "/idempotency-records/lost",
            headers=actor_headers(),
            params={"method": "POST", "canonical_path": forged},
        )
        assert denied.status_code == 404
        assert denied.json() == lookup("absent").json()
    with psycopg.connect(database_url) as db:
        db.execute(
            """UPDATE core.idempotency_records SET completed_at=completed_at-interval '91 days',
                   full_response_expires_at=full_response_expires_at-interval '91 days',
                   minimal_record_expires_at=minimal_record_expires_at-interval '91 days'
                   WHERE scope_key=%s AND idempotency_key='lost'""",
            (pool_id,),
        )
    assert lookup().status_code == 404
    assert lookup().json() == lookup("absent").json()


def test_lookup_requires_current_original_capability(api, run_setup, client, pool_id, monkeypatch):
    path = run_setup["path"] + "/cancel"
    headers = run_setup["headers"]("coord", "lost-cancel")
    ok(api("POST", path, {"reason": "cancel"}, headers=headers))
    base = f"/internal/v1/pools/{pool_id}"
    params = {"method": "POST", "canonical_path": base + path}
    url = base + "/idempotency-records/lost-cancel"
    assert (
        ok(client.get(url, params=params, headers=headers))["result_resource_id"]
        == run_setup["run"]["run_id"]
    )
    grant = run_setup["grants"]["coord"]
    original = grant["resource_ids"]
    grant["resource_ids"] = []
    configure_grants(monkeypatch, run_setup["grants"])
    assert client.get(url, params=params, headers=headers).status_code == 404
    grant["resource_ids"] = original
    run_setup["grants"]["coord"]["capabilities"] = ["execution-read"]
    configure_grants(monkeypatch, run_setup["grants"])
    assert client.get(url, params=params, headers=headers).status_code == 404


def test_lookup_rechecks_membership_and_minimum_role(
    api, suite_definition, pool_id, client, actor_headers, sync_headers
):
    ok(api("POST", "/test-suites", suite_definition, key="lost-role"), 201)
    base = f"/internal/v1/pools/{pool_id}"
    params = {"method": "POST", "canonical_path": base + "/test-suites"}
    for revision, active in [(2, True), (3, False)]:
        ok(
            client.post(
                base + "/actors/sync",
                headers=sync_headers(),
                json={
                    "membership_revision": revision,
                    "actor": {
                        "user_id": "member-1",
                        "display_name": "Member",
                        "role": "GUEST",
                        "is_active": active,
                    },
                },
            )
        )
        headers = actor_headers(role="GUEST", revision=revision)
        hidden = client.get(base + "/idempotency-records/lost-role", headers=headers, params=params)
        absent = client.get(base + "/idempotency-records/absent", headers=headers, params=params)
        assert hidden.status_code == absent.status_code == 404
        assert hidden.json() == absent.json()


def test_pending_pool_scoped_request_has_no_deadlines(pool_id, database_url, client, actor_headers):
    base = f"/internal/v1/pools/{pool_id}"
    with psycopg.connect(database_url) as db:
        db.execute(
            """INSERT INTO core.idempotency_records(scope_key,principal,method,canonical_path,idempotency_key,request_hash)
                      VALUES (%s,'service-api:member-1','PUT',%s,'pending',%s)""",
            (pool_id, base + "/policy", "a" * 64),
        )
    record = ok(
        client.get(
            base + "/idempotency-records/pending",
            headers=actor_headers(),
            params={"method": "PUT", "canonical_path": base + "/policy"},
        )
    )
    assert record["status"] == "IN_PROGRESS" and record["full_response_available"] is False
    assert all(
        record[field] is None
        for field in ("completed_at", "full_response_expires_at", "minimal_record_expires_at")
    )


def test_requirements_recovery_checks_original_role_after_compaction(
    api, client, pool_id, actor_headers, sync_headers, database_url
):
    from .phase_b import seed_task

    seed_task(api)
    base = f"/internal/v1/pools/{pool_id}"
    path = "/tasks/task/requirements"
    ok(
        api(
            "PUT",
            path,
            {
                "expected_requirements_revision": 1,
                "state": "APPROVED",
                "binding_node_ids": ["root"],
                "reason": "verified",
            },
            key="approved",
        )
    )
    with psycopg.connect(database_url) as db:
        db.execute(
            """UPDATE core.idempotency_records SET response_body=NULL
                      WHERE scope_key=%s AND idempotency_key='approved'""",
            (pool_id,),
        )
    url = base + "/idempotency-records/approved"
    params = {"method": "PUT", "canonical_path": base + path}
    assert ok(client.get(url, params=params, headers=actor_headers()))["result_resource_id"] == "task"
    ok(
        client.post(
            base + "/actors/sync",
            headers=sync_headers(),
            json={
                "membership_revision": 2,
                "actor": {"user_id": "member-1", "display_name": "Member", "role": "DEVELOPER"},
            },
        )
    )
    assert (
        client.get(url, params=params, headers=actor_headers(role="DEVELOPER", revision=2)).status_code == 404
    )


def test_failed_repository_probe_retains_result_resource(api, client, pool_id, database_url, monkeypatch):
    repository_id = "failed-probe-repo"
    ok(
        api(
            "POST",
            "/repositories",
            {
                "repository_id": repository_id,
                "connector_id": "git",
                "default_branch": "main",
                "remote_reference": "org/core",
                "credential_reference": "test-key",
                "initial_probe_requires_head": True,
            },
        ),
        201,
    )
    monkeypatch.setenv("CORE_SERVICE_KEY_REPOSITORY_ADAPTER", "test-adapter")
    service_scopes.assign(pool_id, "repository-adapter")
    path = "/repositories/" + repository_id + "/probe-result"
    headers = {
        "X-Internal-Service-Key": "test-adapter",
        "X-Request-Id": "probe",
        "Idempotency-Key": "failed-probe",
    }
    ok(
        api(
            "POST",
            path,
            {
                "state": "READY",
                "object_format": "sha1",
                "capabilities": ["SNAPSHOT"],
                "observed_head_sha": "b" * 40,
                "expected_initial_head_sha": "a" * 40,
            },
            headers=headers,
        ),
        409,
    )
    base = f"/internal/v1/pools/{pool_id}"
    params = {"method": "POST", "canonical_path": base + path}
    for available in (True, False):
        record = ok(client.get(base + "/idempotency-records/failed-probe", headers=headers, params=params))
        assert record["status"] == "FAILED"
        assert record["result_resource_id"] == repository_id
        assert record["full_response_available"] is available
        if available:
            with psycopg.connect(database_url) as db:
                db.execute(
                    """UPDATE core.idempotency_records SET response_body=NULL
                              WHERE scope_key=%s AND idempotency_key='failed-probe'""",
                    (pool_id,),
                )
    service_scopes.revoke(pool_id, "repository-adapter")
    assert (
        client.get(base + "/idempotency-records/failed-probe", headers=headers, params=params).status_code
        == 404
    )
