import pytest
from fastapi.testclient import TestClient

from crewloom_core.api import app


@pytest.mark.parametrize(
    ("overrides", "status", "code"),
    [
        ({"X-Internal-Service-Key": "unknown"}, 401, "UNAUTHENTICATED"),
        ({"X-Internal-Service-Key": None}, 401, "UNAUTHENTICATED"),
        ({"X-Actor-User-Id": "someone"}, 403, "FORBIDDEN"),
        ({"X-Request-Id": None}, 422, "VALIDATION_ERROR"),
        ({"Idempotency-Key": None}, 422, "VALIDATION_ERROR"),
    ],
)
def test_service_headers_checked_before_storage(pool_body, provisioning_headers, overrides, status, code):
    headers = {k: v for k, v in (provisioning_headers | overrides).items() if v is not None}
    with TestClient(app) as client:
        result = client.post("/internal/v1/pools", json=pool_body, headers=headers)
    assert (result.status_code, result.json()["error_code"]) == (status, code)


def test_only_configured_organization_can_be_provisioned(pool_body, provisioning_headers):
    with TestClient(app) as client:
        result = client.post("/internal/v1/pools", json=pool_body | {"org_id": "other"}, headers=provisioning_headers)
    assert (result.status_code, result.json()["error_code"]) == (403, "FORBIDDEN")


def test_general_service_api_key_cannot_create_a_pool(pool_body, provisioning_headers, monkeypatch):
    monkeypatch.setenv("CORE_SERVICE_KEY_SERVICE_API", "general-api")
    monkeypatch.setenv("CORE_SERVICE_KEY_PROVISIONING", "dedicated-provisioner")
    headers = provisioning_headers | {"X-Internal-Service-Key": "general-api"}
    with TestClient(app) as client:
        result = client.post("/internal/v1/pools", json=pool_body, headers=headers)
    assert result.status_code == 401


def test_provisioning_requires_an_unambiguous_service_key(pool_body, provisioning_headers, monkeypatch):
    monkeypatch.setenv("CORE_SERVICE_KEY_MEMBERSHIP_SYNC", provisioning_headers["X-Internal-Service-Key"])
    with TestClient(app) as client:
        result = client.post("/internal/v1/pools", json=pool_body, headers=provisioning_headers)
    assert (result.status_code, result.json()["error_code"]) == (401, "UNAUTHENTICATED")


def test_unconfigured_store_is_retryable(pool_body, provisioning_headers):
    with TestClient(app) as client:
        result = client.post("/internal/v1/pools", json=pool_body, headers=provisioning_headers)
    assert result.status_code == 503
    assert result.json()["retryable"] is True


def test_duplicate_members_rejected_without_creating_a_pool(pool_body, provisioning_headers):
    pool_body["initial_members"] *= 2
    with TestClient(app) as client:
        result = client.post("/internal/v1/pools", json=pool_body, headers=provisioning_headers)
    assert (result.status_code, result.json()["error_code"]) == (422, "VALIDATION_ERROR")
