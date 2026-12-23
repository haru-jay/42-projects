import json
import os
from contextlib import contextmanager
from uuid import uuid4

import httpx2
import pytest
from fastapi.testclient import TestClient

from .phase_b import api, approved_review, run_setup, suite_definition, verified_run

from crewloom_core.api import app
from crewloom_core.db.migrate import migrate


@pytest.fixture(scope="session")
def database_url():
    url = os.environ.get("CREWLOOM_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set CREWLOOM_TEST_DATABASE_URL for PostgreSQL integration tests")
    migrate(url)
    return url


@pytest.fixture
def client(database_url, provisioning_headers, pool_body, monkeypatch):
    monkeypatch.setenv("CORE_DATABASE_URL", database_url)
    monkeypatch.setenv("CORE_SERVICE_KEY_MEMBERSHIP_SYNC", "test-sync")
    monkeypatch.setenv("CORE_MEMBERSHIP_SYNC_ORG_IDS", json.dumps([pool_body["org_id"]]))
    monkeypatch.setenv("CORE_SERVICE_KEY_SERVICE_API", "test-backend")
    monkeypatch.setenv("CORE_SERVICE_KEY_SESSION_MANAGER", "test-session")
    with TestClient(app) as http:
        yield http


@pytest.fixture
def lost_reply(client, monkeypatch):
    """Drop the HTTP reply after the ASGI app returns and its PostgreSQL transaction commits."""
    def disconnect(response):
        response.read()
        assert response.status_code == 202, response.text
        raise httpx2.ReadError("Reply lost", request=response.request)

    @contextmanager
    def drop():
        with monkeypatch.context() as patch:
            patch.setitem(client.event_hooks, "response", [disconnect])
            with pytest.raises(httpx2.ReadError, match="Reply lost"):
                yield

    return drop


@pytest.fixture
def pool_id(client, pool_body, provisioning_headers):
    created = client.post("/internal/v1/pools", json=pool_body, headers=provisioning_headers)
    assert created.status_code == 201, created.text
    return created.json()["pool_id"]


@pytest.fixture
def actor_headers():
    def headers(user="member-1", role="OWNER", revision=1, key=None):
        return {"X-Internal-Service-Key": "test-backend", "X-Request-Id": str(uuid4()),
                "X-Actor-User-Id": user, "X-Actor-Role": role,
                "X-Actor-Membership-Revision": str(revision), "Idempotency-Key": key or str(uuid4())}
    return headers


@pytest.fixture
def sync_headers():
    def headers(key=None):
        return {"X-Internal-Service-Key": "test-sync", "X-Request-Id": str(uuid4()),
                "Idempotency-Key": key or str(uuid4())}
    return headers
