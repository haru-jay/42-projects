import json
from uuid import uuid4

import pytest
from starlette.requests import Request

from crewloom_core.api import access
from crewloom_core.config import Settings
from crewloom_core.contracts import shared_schemas as s


def request(key):
    return Request(
        {"type": "http", "headers": [(b"x-internal-service-key", key.encode()), (b"x-request-id", b"test")]}
    )


def test_scoped_credentials_have_separate_principals_and_object_grants(monkeypatch, tmp_path):
    pool, resource = uuid4(), uuid4()
    config = {
        "key": "controller-test",
        "capabilities": ["runner-control"],
        "pool_ids": [str(pool)],
        "repository_ids": ["core"],
    }
    monkeypatch.setenv("CORE_PHASE_B_CREDENTIALS", json.dumps({"control": config}))
    path = tmp_path / "assignments.json"
    path.write_text(json.dumps({"control": [str(resource)]}), encoding="utf-8")
    monkeypatch.setenv("CORE_PHASE_B_ASSIGNMENTS_FILE", str(path))
    settings = Settings().with_current_assignments()
    assert access.authenticate(request("controller-test"), settings) == "phase-b:control"
    ctx = access.PoolAccess(
        None,
        request("controller-test"),
        pool,
        "control",
        "GUEST",
        "phase-b:control",
        1,
        settings,
        service_identity="control",
    )
    ctx.require_resource(resource)
    with pytest.raises(access.DomainError) as denied:
        ctx.require_resource(uuid4())
    assert denied.value.status == 403
    monkeypatch.setenv("CORE_SERVICE_KEY_SERVICE_API", "controller-test")
    with pytest.raises(access.DomainError) as ambiguous:
        access.authenticate(request("controller-test"), Settings())
    assert ambiguous.value.status == 401


def test_pre_start_failure_contract_separates_failed_from_pending():
    payload = {
        "run_id": str(uuid4()),
        "candidate_commit_sha": "1" * 40,
        "executed": False,
        "failure_reason": "PRE_START_FAILURE",
        "completed_at": "2026-11-01T00:00:00Z",
    }
    assert hasattr(s, "PreStartFailureResult")
    assert s.PreStartFailureResult.model_validate(payload).executed is False
    error = s.ErrorResponse(
        error_code=s.ErrorCode.STAMP_UNAVAILABLE,
        message="Failed before start",
        details={"run_status": "FAILED", "failure_reason": "PRE_START_FAILURE"},
    )
    assert error.details["run_status"] == "FAILED"
