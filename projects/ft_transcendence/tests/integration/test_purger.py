"""The database owner installs migrations; the clients exercise three restricted logins."""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest

from crewloom_core.db.migrate import migrate
from .test_merge_operations import merge_case
from .test_rag import config, node, provider


def role_url(role):
    value = os.getenv(f"CREWLOOM_TEST_{role}DATABASE_URL")
    if not value:
        pytest.skip("Set the isolated PostgreSQL owner, runtime, coordinator and purger DSNs")
    return value


@pytest.fixture(scope="module")
def database_url():
    migrate(role_url(""))
    return role_url("RUNTIME_")


def query(url, statement, *args):
    with psycopg.connect(url) as db:
        result = db.execute(statement, args)
        return result.fetchone() if result.description else None


def request_deletion(url, pool, days=0):
    with psycopg.connect(url) as db:
        db.execute("UPDATE core.knowledge_pools SET lifecycle='DELETING' WHERE pool_id=%s", (pool,))
        return db.execute("""
            INSERT INTO core.pool_deletions(pool_id,state,retention_days,requested_by,reason)
            VALUES (%s,'DRAINING',%s,'actor','sensitive reason') RETURNING deletion_id
        """, (pool, days)).fetchone()[0]


def evidence(pool, deletion, stage):
    return query(role_url("COORDINATOR_"), """
        SELECT core.record_deletion_receipt(%s,%s,%s,%s,'fixture-coordinator',clock_timestamp())
    """, pool, deletion, stage, stage.lower())[0]


def finish_hold(url, deletion):
    query(url, """
        UPDATE core.pool_deletions SET state='PURGING',
        retain_until=clock_timestamp()+retention_days*interval '24 hours' WHERE deletion_id=%s
    """, deletion)


def purge(pool, deletion):
    return query(role_url("PURGER_"), "SELECT core.purge_pool(%s,%s)", pool, deletion)[0]


def cli(*args):
    return subprocess.run([sys.executable, "-m", "crewloom_core.db.purge", *args],
                          env=os.environ | {"CORE_PURGER_DATABASE_URL": role_url("PURGER_")},
                          text=True, capture_output=True, check=False)


def test_privilege_boundary_and_retention(database_url, pool_id):
    deletion = request_deletion(database_url, pool_id, days=1)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        query(database_url, "SELECT core.purge_pool(%s,%s)", pool_id, deletion)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        query(database_url, """SELECT core.record_deletion_receipt(
            %s,%s,'DRAINED','fake','forged',clock_timestamp())""", pool_id, deletion)
    for statement in (
        "UPDATE core.pool_deletions SET external_evidence='{}'::jsonb || jsonb_build_object('DRAINED',true) WHERE deletion_id=%s",
        "UPDATE core.pool_deletions SET retention_days=0 WHERE deletion_id=%s",
        "UPDATE core.pool_deletions SET state='DELETED' WHERE deletion_id=%s",
        "DELETE FROM core.pool_deletions WHERE deletion_id=%s",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            query(database_url, statement, deletion)
    assert purge(pool_id, deletion) == "NOT_READY"
    assert evidence(pool_id, deletion, "DRAINED")
    finish_hold(database_url, deletion)
    with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState):
        evidence(pool_id, deletion, "ARTIFACTS_PURGED")
    assert purge(pool_id, deletion) == "NOT_READY"
    assert purge(uuid4(), deletion) == "NOT_FOUND"
    with psycopg.connect(database_url) as db, pytest.raises(psycopg.errors.RaiseException):
        db.execute("SELECT set_config('crewloom.purging','on',true)")
        db.execute("UPDATE core.pool_policy_revisions SET policy='{}' WHERE pool_id=%s", (pool_id,))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        query(role_url("PURGER_"), "DELETE FROM core.actor_snapshots WHERE pool_id=%s", pool_id)
    for statement in ("SET ROLE crewloom_purger", "TRUNCATE core.node_revisions",
                      "ALTER TABLE core.node_revisions DISABLE TRIGGER immutable_fact"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            query(database_url, statement)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        query(database_url, "DELETE FROM core.actor_snapshots WHERE pool_id=%s", pool_id)


def test_cli_erases_review_and_preserves_other_pool(database_url, pool_id, pool_body,
                                                     client, provisioning_headers, merge_case):
    other = client.post("/internal/v1/pools", json=pool_body | {"project_id": "survivor"},
                        headers=provisioning_headers | {"Idempotency-Key": "keep"}).json()["pool_id"]
    with psycopg.connect(database_url) as db:
        # Organization IDs are arbitrary strings, including the UUID of another pool.
        db.execute("""INSERT INTO core.idempotency_records(scope_key,principal,method,canonical_path,
                      idempotency_key,request_hash,result_resource_id) VALUES
                      (%s,'provisioning','POST','/internal/v1/pools','collision',repeat('a',64),%s)""",
                   (pool_id, other))
        db.execute("""INSERT INTO core.knowledge_nodes(pool_id,node_id,node_type,current_revision,min_role)
                      VALUES (%s,'copy','REQ',1,'GUEST')""", (other,))
        db.execute("""
            INSERT INTO core.node_revisions(pool_id,node_id,revision_number,content,change_reason,created_by,
                author_snapshot,approved_by) VALUES (%s,'copy',1,'{"title":"local copy"}','seed','a','{}','a')
        """, (other,))
        db.execute("""INSERT INTO core.org_shared_links(destination_pool_id,destination_node_id,destination_revision,
                      source_pool_id,source_node_id,source_revision,source_title,source_content_hash)
                      VALUES (%s,'copy',1,%s,'contract',1,'frozen title',repeat('a',64))""", (other, pool_id))
        db.execute("""INSERT INTO core.rag_configuration_revisions VALUES
                      (%s,1,'{}','secret-reference','a')""", (pool_id,))
    deletion = request_deletion(database_url, pool_id)
    path = f"/internal/v1/pools/{pool_id}/deletions"
    query(database_url, """INSERT INTO core.idempotency_records(scope_key,principal,method,canonical_path,
          idempotency_key,request_hash,result_resource_id,response_body,status,completed_at,
          full_response_expires_at,minimal_record_expires_at) VALUES
          (%s,'service-api:actor','POST',%s,'recover',repeat('a',64),%s,'{"reason":"sensitive"}','COMPLETED',
           now(),now()+interval '720 hours',now()+interval '2160 hours')""",
          pool_id, path, str(deletion))
    assert evidence(pool_id, deletion, "DRAINED")
    finish_hold(database_url, deletion)
    assert purge(pool_id, deletion) == "NOT_READY"
    assert evidence(pool_id, deletion, "ARTIFACTS_PURGED")
    assert purge(pool_id, deletion) == "NOT_READY"  # Active branch writer has not been fenced.
    op = merge_case[0]["operation_id"]
    query(database_url, "UPDATE core.merge_operations SET state='ABORTED' WHERE operation_id=%s", op)
    result = cli(pool_id, str(deletion))
    assert (result.returncode, result.stdout.strip()) == (0, "DELETED"), result.stderr
    assert purge(pool_id, deletion) == "DELETED"
    for statement in ("DELETE FROM core.idempotency_records WHERE scope_key=%s AND canonical_path=%s",
                      "UPDATE core.idempotency_records SET result_resource_id='wrong' WHERE scope_key=%s AND canonical_path=%s"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            query(database_url, statement, pool_id, path)
    with psycopg.connect(database_url) as db:
        assert db.execute("""SELECT lifecycle,project_name,automation_policy FROM core.knowledge_pools
                             WHERE pool_id=%s""", (pool_id,)).fetchone() == ("DELETED", "", {})
        state, requester, reason, err, receipts, purger = db.execute("""
            SELECT state,requested_by,reason,last_error,external_evidence,purged_by FROM core.pool_deletions
            WHERE deletion_id=%s""", (deletion,)).fetchone()
        assert (state, requester, reason, err, purger) == ("DELETED", "", "", None, "crewloom_purger")
        assert {stage: r["principal"] for stage, r in receipts.items()} == {
            "DRAINED": "fixture-coordinator", "ARTIFACTS_PURGED": "fixture-coordinator"}
        for table in ("review_packages", "verification_runs", "node_revisions", "actor_snapshots",
                      "pool_policy_revisions", "artifact_catalog", "context_packs", "rag_configuration_revisions"):
            assert not db.execute(f"SELECT 1 FROM core.{table} WHERE pool_id=%s", (pool_id,)).fetchone()
        assert db.execute("""SELECT source_title FROM core.org_shared_links WHERE destination_pool_id=%s""",
                          (other,)).fetchone() == ("frozen title",)
        assert db.execute("""SELECT principal,response_body,lookup_scope FROM core.idempotency_records
                             WHERE scope_key=%s AND canonical_path=%s""",
                          (pool_id, path)).fetchall() == [("provisioning", None, None)]
        assert db.execute("""SELECT result_resource_id FROM core.idempotency_records
                             WHERE scope_key=%s AND idempotency_key='collision'""", (pool_id,)).fetchone() == (other,)
        assert db.execute("""SELECT result_resource_id FROM core.idempotency_records
                             WHERE scope_key=%s AND principal='provisioning'""",
                          (pool_body["org_id"],)).fetchall() == [(other,)]


def test_failed_cleanup_is_atomic_and_retryable(database_url, pool_id, client, actor_headers):
    deletion = request_deletion(database_url, pool_id)
    evidence(pool_id, deletion, "DRAINED")
    finish_hold(database_url, deletion)
    evidence(pool_id, deletion, "ARTIFACTS_PURGED")
    # A future dependency missing from the purge plan must roll every delete back.
    with psycopg.connect(role_url("")) as db:
        db.execute("""CREATE TABLE core.test_purger_pin(pool_id uuid, user_id text,
                   FOREIGN KEY(pool_id,user_id) REFERENCES core.actor_snapshots DEFERRABLE INITIALLY DEFERRED)""")
        db.execute("INSERT INTO core.test_purger_pin VALUES (%s,'member-1')", (pool_id,))
    try:
        assert purge(pool_id, deletion) == "FAILED"
        assert query(database_url, "SELECT state FROM core.pool_deletions WHERE deletion_id=%s", deletion) == ("FAILED",)
        assert query(database_url, "SELECT 1 FROM core.pool_policy_revisions WHERE pool_id=%s", pool_id)
    finally:
        query(role_url(""), "DROP TABLE core.test_purger_pin")
    retried = client.post(f"/internal/v1/pools/{pool_id}/deletions/{deletion}/retry", headers=actor_headers())
    assert retried.status_code == 200, retried.text
    assert retried.json()["state"] == "PURGING"
    with ThreadPoolExecutor(2) as executor:
        results = [executor.submit(purge, pool_id, deletion) for _ in range(2)]
        assert [result.result(timeout=10) for result in results] == ["DELETED", "DELETED"]


def test_batch_skips_busy_or_locked_pool(database_url, pool_id):
    job, = query(database_url, """
        INSERT INTO core.derived_jobs(pool_id,kind,input_fingerprint,payload,state,requested_by,
            membership_revision,claim_token,locked_until) VALUES (%s,'INDEX','batch-test','{}',
            'RUNNING','member-1',1,gen_random_uuid(),now()+interval '1 hour') RETURNING job_id
    """, pool_id)
    deletion = request_deletion(database_url, pool_id)
    evidence(pool_id, deletion, "DRAINED")
    finish_hold(database_url, deletion)
    evidence(pool_id, deletion, "ARTIFACTS_PURGED")
    assert purge(pool_id, deletion) == "NOT_READY"
    with psycopg.connect(database_url) as isolation:
        isolation.execute("""SELECT 1 FROM core.knowledge_pools WHERE lifecycle='DELETING'
                             AND pool_id<>%s FOR UPDATE""", (pool_id,))
        assert query(role_url("PURGER_"), "SELECT core.purge_next_pool()") == ("IDLE",)
        query(database_url, """UPDATE core.derived_jobs SET state='FAILED',claim_token=NULL,locked_until=NULL
                               WHERE job_id=%s""", job)
        with psycopg.connect(database_url) as db:
            db.execute("SELECT 1 FROM core.knowledge_pools WHERE pool_id=%s FOR UPDATE", (pool_id,))
            assert query(role_url("PURGER_"), "SELECT core.purge_next_pool()") == ("IDLE",)
        result = cli("--once")
    assert (result.returncode, result.stdout.strip()) == (0, "DELETED"), result.stderr
    assert purge(pool_id, deletion) == "DELETED"


def test_inflight_rag_call_blocks_only_its_pool(database_url, pool_id, pool_body, api,
                                                 client, provisioning_headers, provider, monkeypatch, actor_headers):
    from crewloom_core.worker import models

    other = client.post("/internal/v1/pools", json=pool_body | {"project_id": "later-deletion"},
                        headers=provisioning_headers | {"Idempotency-Key": "other"}).json()["pool_id"]
    assert config(api).status_code == 200
    node(api, "hold", content_markdown="inventory")
    original = models.generate
    deletions = {}

    def during_generation(*args, **kwargs):
        for pool in (pool_id, other):
            project, revision = query(database_url, """SELECT project_id,pool_revision FROM core.knowledge_pools
                                                        WHERE pool_id=%s""", pool)
            created = client.post(f"/internal/v1/pools/{pool}/deletions", headers=actor_headers(), json={
                "expected_pool_revision": revision, "confirmation_project_id": project,
                "retention_days": 0, "reason": "drain active query",
            })
            assert created.status_code == 202, created.text
            deletion = created.json()["deletion_id"]
            evidence(pool, deletion, "DRAINED")
            finish_hold(database_url, deletion)
            evidence(pool, deletion, "ARTIFACTS_PURGED")
            deletions[pool] = deletion
        assert purge(pool_id, deletions[pool_id]) == "NOT_READY"
        with psycopg.connect(database_url) as isolation:
            isolation.execute("""SELECT 1 FROM core.knowledge_pools WHERE lifecycle='DELETING'
                AND pool_id NOT IN (%s,%s) FOR UPDATE""", (pool_id, other))
            assert query(role_url("PURGER_"), "SELECT core.purge_next_pool()") == ("DELETED",)
        assert query(database_url, "SELECT lifecycle FROM core.knowledge_pools WHERE pool_id=%s", other) == ("DELETED",)
        return original(*args, **kwargs)

    monkeypatch.setattr(models, "generate", during_generation)
    response = api("POST", "/rag/query", {"question": "inventory"})
    assert response.status_code == 409, response.text
    assert purge(pool_id, deletions[pool_id]) == "DELETED"


def test_notify_only_job_is_terminal(database_url, pool_id):
    query(database_url, """INSERT INTO core.derived_jobs(pool_id,kind,input_fingerprint,payload,
        state,requested_by,membership_revision) VALUES (%s,'INDEX','notify-only','{}','NOTIFIED','member-1',1)""",
          pool_id)
    deletion = request_deletion(database_url, pool_id)
    evidence(pool_id, deletion, "DRAINED")
    finish_hold(database_url, deletion)
    evidence(pool_id, deletion, "ARTIFACTS_PURGED")
    assert purge(pool_id, deletion) == "DELETED"
