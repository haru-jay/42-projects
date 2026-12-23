import os
import subprocess
import sys
import time
from contextlib import nullcontext
from uuid import uuid4

import psycopg
import pytest

from crewloom_core.api.access import DomainError, database
from crewloom_core.config import Settings
from crewloom_core.db import operations


def wait_for(check):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.25)
    pytest.fail("Timed out waiting for the database-backed process state")


def test_release_schema_controls_api_and_worker(client, database_url, monkeypatch):
    assert client.get("/readyz").json() == {"status": "ready"}
    with psycopg.connect(database_url) as db:
        db.execute("INSERT INTO core.schema_migrations(version) VALUES (1000000)")
    try:
        assert client.get("/healthz").status_code == 200
        assert client.get("/readyz").status_code == 503
        result = subprocess.run([sys.executable, "-m", "crewloom_core.worker", "--once"],
                                capture_output=True, timeout=15)
        assert result.returncode != 0
    finally:
        with psycopg.connect(database_url) as db:
            db.execute("DELETE FROM core.schema_migrations WHERE version=1000000")
    monkeypatch.setenv("CORE_DATABASE_URL", "postgresql://localhost:1/no-service?connect_timeout=1")
    assert client.get("/readyz").status_code == 503
    assert client.get("/healthz").status_code == 200


def test_backup_waits_for_transactions_and_fresh_live_worker(
    client, database_url, pool_body, provisioning_headers, monkeypatch,
):
    runtime = os.environ.get("CREWLOOM_TEST_RUNTIME_DATABASE_URL")
    if not runtime:
        pytest.skip("Set CREWLOOM_TEST_RUNTIME_DATABASE_URL for process and role checks")
    instance = str(uuid4())
    monkeypatch.setenv("CORE_DATABASE_URL", runtime)
    monkeypatch.setenv("CORE_WORKER_INSTANCE_ID", instance)
    monkeypatch.setenv("CORE_WORKER_INSTANCE_IDS", '["' + instance + '"]')
    monkeypatch.setenv("CORE_SERVICE_KEY_BACKUP", "test-backup")
    backup = "/internal/ops/backups/" + str(uuid4())
    other = "/internal/ops/backups/" + str(uuid4())
    headers = {"X-Request-Id": "backup-test", "X-Internal-Service-Key": "test-backup"}
    worker_command = [sys.executable, "-m", "crewloom_core.worker"]
    # Start the actual worker while intake is already fenced; it must never pick up other tests' jobs.
    assert client.put(backup + "/quiesce", headers=provisioning_headers).status_code == 403
    assert client.post("/internal/v1/pools", headers=headers, json=pool_body).status_code == 403
    worker = None
    try:
        with psycopg.connect(runtime) as admitted:
            assert operations.admit(admitted, operations.API) is None
            result = client.put(backup + "/quiesce", headers=headers)
            assert result.status_code == 200, result.text
            assert result.json()["api_quiesced"] is False
            assert result.json()["worker_quiesced"] is False
            assert client.get("/readyz").status_code == 503
            assert client.get("/healthz").status_code == 200
            assert client.put(other + "/quiesce", headers=headers).status_code == 409
            assert client.put(backup + "/quiesce", headers=headers).json()["state"] == "DRAINING"
            rejected = client.post("/internal/v1/pools", headers=provisioning_headers, json=pool_body)
            assert rejected.status_code == 503 and rejected.json()["retryable"]
        assert client.get(backup + "/status", headers=headers).json()["api_quiesced"]
        assert subprocess.run([*worker_command, "--health"], capture_output=True, timeout=15).returncode == 1
        def state():
            return client.get(backup + "/status", headers=headers).json()["state"]

        worker = subprocess.Popen(worker_command)
        wait_for(lambda: state() == "QUIESCED")
        monkeypatch.setenv("CORE_WORKER_INSTANCE_IDS", '["' + instance + '","missing-replica"]')
        assert state() == "DRAINING"
        monkeypatch.setenv("CORE_WORKER_INSTANCE_IDS", '["' + instance + '"]')
        assert subprocess.run([*worker_command, "--health"], capture_output=True, timeout=15).returncode == 0
        worker.terminate()
        worker.wait(timeout=15)
        wait_for(lambda: state() == "DRAINING")
        worker = subprocess.Popen(worker_command)
        wait_for(lambda: state() == "QUIESCED")
    finally:
        if worker and worker.poll() is None:
            worker.terminate()
            worker.wait(timeout=15)
        client.put(backup + "/resume", headers=headers)
    assert client.put(backup + "/resume", headers=headers).json()["state"] == "RESUMED"
    assert client.put(backup + "/quiesce", headers=headers).json()["state"] == "RESUMED"
    assert client.get("/readyz").status_code == 200
    assert client.post("/internal/v1/pools", headers=provisioning_headers, json=pool_body).status_code == 201
    try:
        assert client.put(other + "/quiesce", headers=headers).json()["state"] == "DRAINING"
        client.put(backup + "/resume", headers=headers)
        assert client.get("/readyz").status_code == 503
    finally:
        client.put(other + "/resume", headers=headers)


def test_restored_backup_requires_the_recorded_id_and_resumes_idempotently(client, database_url, monkeypatch):
    manifest_id = uuid4()
    backup = f"/internal/ops/backups/{manifest_id}"
    headers = {"X-Request-Id": "restore", "X-Internal-Service-Key": "test-backup"}
    monkeypatch.setenv("CORE_SERVICE_KEY_BACKUP", "test-backup")
    monkeypatch.setenv("CORE_DATABASE_URL", os.environ.get("CREWLOOM_TEST_RUNTIME_DATABASE_URL", database_url))
    # A restored dump contains the fence committed before the snapshot.
    with psycopg.connect(database_url) as db:
        db.execute("INSERT INTO core.backup_requests(backup_id) VALUES (%s)", (manifest_id,))
    try:
        assert client.get("/healthz").status_code == 200
        assert client.get("/readyz").status_code == 503
        unknown = client.put(f"/internal/ops/backups/{uuid4()}/resume", headers=headers)
        assert unknown.status_code == 404
        assert client.get("/readyz").status_code == 503

        for _ in range(2):
            resumed = client.put(backup + "/resume", headers=headers)
            assert resumed.status_code == 200, resumed.text
            assert resumed.json() == {"backup_id": str(manifest_id), "state": "RESUMED"}
            assert client.get("/readyz").status_code == 200
    finally:
        with psycopg.connect(database_url) as db:
            db.execute("DELETE FROM core.backup_requests WHERE backup_id=%s", (manifest_id,))


def test_restored_backup_leaves_other_unresolved_ids_fenced(client, database_url, monkeypatch):
    manifest_id, other_id = uuid4(), uuid4()
    headers = {"X-Request-Id": "restore", "X-Internal-Service-Key": "test-backup"}
    monkeypatch.setenv("CORE_SERVICE_KEY_BACKUP", "test-backup")
    # Exercise an inconsistent restore without changing the test database's committed schema.
    with psycopg.connect(database_url) as db, db.transaction(force_rollback=True):
        db.execute("DROP INDEX core.one_active_backup")
        db.execute("INSERT INTO core.backup_requests(backup_id) VALUES (%s), (%s)", (manifest_id, other_id))
        monkeypatch.setattr("crewloom_core.api.operations.database", lambda settings: nullcontext(db))
        resumed = client.put(f"/internal/ops/backups/{manifest_id}/resume", headers=headers)
        assert resumed.status_code == 200, resumed.text
        assert resumed.json() == {"backup_id": str(manifest_id), "state": "RESUMED"}
        assert client.get("/readyz").status_code == 503
        assert db.execute("SELECT backup_id FROM core.backup_requests WHERE resumed_at IS NULL").fetchall() == [
            (other_id,)
        ]


def test_first_long_worker_cycle_is_healthy_before_its_first_heartbeat(
    client, database_url, monkeypatch,
):
    runtime = os.environ.get("CREWLOOM_TEST_RUNTIME_DATABASE_URL")
    if not runtime:
        pytest.skip("Set CREWLOOM_TEST_RUNTIME_DATABASE_URL for the worker process check")
    instance, backup_id = str(uuid4()), uuid4()
    monkeypatch.setenv("CORE_DATABASE_URL", runtime)
    monkeypatch.setenv("CORE_WORKER_INSTANCE_ID", instance)
    monkeypatch.setenv("CORE_WORKER_INSTANCE_IDS", '["' + instance + '"]')
    monkeypatch.setenv("CORE_SERVICE_KEY_BACKUP", "test-backup")
    backup = f"/internal/ops/backups/{backup_id}"
    headers = {"X-Request-Id": "first-poll", "X-Internal-Service-Key": "test-backup"}
    with psycopg.connect(database_url) as blocked:
        blocked.execute("LOCK TABLE core.shared_update_deliveries,core.derived_jobs IN ACCESS EXCLUSIVE MODE")
        worker = subprocess.Popen([sys.executable, "-m", "crewloom_core.worker"])
        try:
            def running():
                with psycopg.connect(runtime) as observation:
                    return any(name == instance and healthy for name, _, healthy in operations.live_instances(observation))

            wait_for(running)
            with psycopg.connect(runtime) as db:
                assert db.execute("""SELECT last_poll='-infinity' FROM core.analysis_worker_instances
                                     WHERE instance_id=%s""", (instance,)).fetchone() == (True,)
            assert subprocess.run([sys.executable, "-m", "crewloom_core.worker", "--health"],
                                  capture_output=True, timeout=15).returncode == 0
            result = client.put(backup + "/quiesce", headers=headers).json()
            assert result["state"] == "DRAINING" and result["active_worker_transactions"] > 0
        finally:
            # Drop the blocked claim connection before releasing fixture tables containing other tests' work.
            worker.kill()
            worker.wait(timeout=15)
            client.put(backup + "/resume", headers=headers)


def test_snapshot_traffic_and_direct_purger_cannot_cross_backup_fence(client, database_url, monkeypatch):
    runtime = os.environ.get("CREWLOOM_TEST_RUNTIME_DATABASE_URL")
    purger = os.environ.get("CREWLOOM_TEST_PURGER_DATABASE_URL")
    if not (runtime and purger):
        pytest.skip("Set the isolated runtime and purger DSNs")
    monkeypatch.setenv("CORE_DATABASE_URL", runtime)
    monkeypatch.setenv("CORE_SERVICE_KEY_BACKUP", "test-backup")
    headers = {"X-Request-Id": "sql-drain", "X-Internal-Service-Key": "test-backup"}
    backup = "/internal/ops/backups/" + str(uuid4())
    target = (uuid4(), uuid4())
    try:
        with psycopg.connect(purger) as inflight:
            assert inflight.execute("SELECT core.purge_pool(%s,%s)", target).fetchone() == ("NOT_FOUND",)
            assert client.put(backup + "/quiesce", headers=headers).json()["api_quiesced"] is False
        assert client.get(backup + "/status", headers=headers).json()["api_quiesced"]
        with psycopg.connect(purger) as fresh:
            assert fresh.execute("SELECT core.purge_pool(%s,%s)", target).fetchone() == ("NOT_READY",)
            assert fresh.execute("SELECT core.purge_next_pool()").fetchone() == ("NOT_READY",)
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                fresh.execute("SELECT core.finish_admitted_pool(%s,%s)", target)
        # Post-fence snapshot requests must reject before trying to acquire any admission lock.
        with psycopg.connect(runtime) as held:
            held.execute("SELECT pg_advisory_xact_lock(%s,%s)", (operations.LOCK_NAMESPACE, operations.API))
            limited_dsn = psycopg.conninfo.make_conninfo(runtime, options="-c lock_timeout=250ms")
            with pytest.raises(DomainError, match="Backup in progress"), database(
                Settings(database_url=limited_dsn), domain=True, snapshot_read=True
            ):
                pytest.fail("Snapshot work entered a fenced database")
    finally:
        client.put(backup + "/resume", headers=headers)
