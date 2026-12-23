import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import psycopg
import pytest
from fastapi.testclient import TestClient

from crewloom_core.api import app
from crewloom_core.contracts.shared_schemas import AutomationPolicy, CreatePoolResponse


@pytest.fixture(scope="module")
def database_url():
    url = os.getenv("CREWLOOM_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set CREWLOOM_TEST_DATABASE_URL to a dedicated PostgreSQL test database")
    from crewloom_core.db.migrate import migrate

    migrate(url)
    migrate(url)
    return url


@pytest.fixture
def client(database_url, provisioning_headers, monkeypatch):
    monkeypatch.setenv("CORE_DATABASE_URL", database_url)
    with TestClient(app) as http:
        yield http


def test_first_create_and_replays(client, database_url, pool_body, provisioning_headers):
    policy = AutomationPolicy(task_creation="NOTIFY_ONLY").model_dump(mode="json")
    pool_body["org_policy_snapshot"] = {
        "org_policy_revision": 7, "policy": policy, "review_reuse": "NEVER",
    }
    first = client.post("/internal/v1/pools", headers=provisioning_headers, json=pool_body)
    assert first.status_code == 201, first.text
    pool = CreatePoolResponse.model_validate(first.json())
    assert pool.pool_revision == 1
    assert pool.automation_policy.model_dump(mode="json") == policy

    replay = client.post("/internal/v1/pools", headers=provisioning_headers, json=pool_body)
    assert (replay.status_code, replay.json()) == (201, first.json())
    changed = pool_body | {"project_name": "다른 이름", "initial_members": [], "org_policy_snapshot": None}
    conflict = client.post("/internal/v1/pools", headers=provisioning_headers, json=changed)
    assert (conflict.status_code, conflict.json()["error_code"]) == (409, "IDEMPOTENCY_CONFLICT")
    existing = client.post("/internal/v1/pools", headers=provisioning_headers | {"Idempotency-Key": "new-key"}, json=changed)
    assert (existing.status_code, existing.json()) == (200, first.json())

    with psycopg.connect(database_url) as db:
        assert db.execute("""
            SELECT p.project_name, c.next_fence, e.last_delivery_seq, l.layout_revision,
                   a.display_name, a.role, a.membership_revision, r.inherited_org_revision,
                   r.review_reuse, r.revision, r.policy
            FROM core.knowledge_pools p
            JOIN core.pool_controls c USING (pool_id)
            JOIN core.event_delivery_counters e USING (pool_id)
            JOIN core.canvas_layout_versions l USING (pool_id)
            JOIN core.actor_snapshots a USING (pool_id)
            JOIN core.pool_policy_revisions r USING (pool_id)
            WHERE p.pool_id = %s
        """, (pool.pool_id,)).fetchone() == ("프로젝트", 0, 0, 1, "민지", "OWNER", 1, 7, "NEVER", 1, policy)


@pytest.mark.parametrize("reuse_key", [True, False])
def test_concurrent_requests_create_one_pool(client, pool_body, provisioning_headers, reuse_key):
    barrier = Barrier(4)

    def create(index):
        key = "shared" if reuse_key else f"parallel-{index}"
        barrier.wait(timeout=10)
        return client.post("/internal/v1/pools", json=pool_body, headers=provisioning_headers | {"Idempotency-Key": key})

    with ThreadPoolExecutor(max_workers=4) as executor:
        responses = list(executor.map(create, range(4)))
    assert sorted(r.status_code for r in responses) == ([201] * 4 if reuse_key else [200, 200, 200, 201])
    assert len({r.json()["pool_id"] for r in responses}) == 1
    assert responses[0].json()["automation_policy"] == AutomationPolicy().model_dump(mode="json")


def test_failed_transaction_can_be_retried(database_url, pool_body):
    from crewloom_core.contracts.shared_schemas import CreatePoolRequest
    from crewloom_core.db.pools import provision_pool

    request = CreatePoolRequest.model_validate(pool_body)
    with psycopg.connect(database_url) as db:
        with pytest.raises(RuntimeError, match="simulate rollback"):
            with db.transaction():
                assert provision_pool(db, request, "retry")[0] == 201
                raise RuntimeError("simulate rollback")
        assert provision_pool(db, request, "retry")[0] == 201
        created, completed, full_days, minimal_days = db.execute("""
            SELECT created_at, completed_at, full_response_expires_at - completed_at,
                   minimal_record_expires_at - completed_at
            FROM core.idempotency_records WHERE scope_key = %s AND idempotency_key = 'retry'
        """, (request.org_id,)).fetchone()
        assert completed > created
        assert (full_days.days, minimal_days.days) == (30, 90)


@pytest.mark.parametrize("lifecycle", ["DELETING", "DELETED"])
def test_nonactive_project_rejects_original_and_new_keys(client, database_url, pool_body, provisioning_headers, lifecycle):
    first = client.post("/internal/v1/pools", headers=provisioning_headers, json=pool_body)
    assert first.status_code == 201
    with psycopg.connect(database_url) as db:
        db.execute("UPDATE core.knowledge_pools SET lifecycle = %s WHERE pool_id = %s",
                   (lifecycle, first.json()["pool_id"]))
    for key in (provisioning_headers["Idempotency-Key"], "recreate"):
        result = client.post("/internal/v1/pools", headers=provisioning_headers | {"Idempotency-Key": key}, json=pool_body)
        assert result.status_code == 409
        assert result.json()["error_code"] == "POOL_DELETING"
