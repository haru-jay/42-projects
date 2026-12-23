from uuid import uuid4

import pytest
from pydantic import ValidationError

from crewloom_core.contracts.shared_schemas import ActivitySequenceQuery, ActivitySequenceStatusView


def test_sequence_lookup_requires_key_and_only_compares_an_accepted_request():
    query = {"sequence_no": 7, "request_key": "delivery-7"}
    assert ActivitySequenceQuery.model_validate(query).model_dump() == query
    base = {"sequence_no": 7, "session_id": "session"}
    receipt = {"accepted_pack_id": uuid4(), "job_id": uuid4()}
    matched = ActivitySequenceStatusView(**base, status="ACCEPTED", request_key_matches=True, **receipt)
    assert matched.accepted_pack_id == receipt["accepted_pack_id"]
    assert matched.job_id == receipt["job_id"]
    for partial in ({}, {"job_id": receipt["job_id"]}, {"accepted_pack_id": receipt["accepted_pack_id"]}):
        with pytest.raises(ValidationError):
            ActivitySequenceStatusView(**base, status="ACCEPTED", request_key_matches=True, **partial)
    for status, matches in [("ACCEPTED", False), ("NOT_ACCEPTED", None), ("UNDETERMINED", None)]:
        result = ActivitySequenceStatusView(**base, status=status, request_key_matches=matches)
        assert "request_key" not in result.model_dump()
        for field, value in receipt.items():
            with pytest.raises(ValidationError):
                ActivitySequenceStatusView(**base, status=status, request_key_matches=matches, **{field: value})
    for status, matches in [("ACCEPTED", None), ("NOT_ACCEPTED", False), ("UNDETERMINED", True)]:
        with pytest.raises(ValidationError):
            ActivitySequenceStatusView(**base, status=status, request_key_matches=matches)


def test_published_session_routes_describe_the_actual_callers():
    from crewloom_core.api import app

    paths = app.openapi()["paths"]
    prefix = "/internal/v1/pools/{pool_id}"
    for method, path, delegated in [
        ("post", "/events/agent-activity", False),
        ("get", "/sessions/{session_id}/activity-sequence", False),
        ("post", "/tasks/{task_node_id}/change-relevance", True),
    ]:
        operation = paths[prefix + path][method]
        expected = {"X-Internal-Service-Key", "X-Request-Id"}
        if method == "post":
            expected.add("Idempotency-Key")
        if delegated:
            expected.update({"X-Actor-User-Id", "X-Actor-Role", "X-Actor-Membership-Revision"})
        headers = {p["name"] for p in operation["parameters"] if p["in"] == "header" and p["required"]}
        assert headers == expected
        assert operation["x-crewloom-service"] == "session-manager"
        for status in ("401", "403", "404", "409", "422", "503"):
            assert operation["responses"][status]["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorResponse")


def test_backup_contract_types_both_active_and_resumed_states():
    from crewloom_core.api import app

    paths = app.openapi()["paths"]
    base = "/internal/ops/backups/{backup_id}/"
    for method, path in [("put", "quiesce"), ("get", "status"), ("put", "resume")]:
        operation = paths[base + path][method]
        headers = {p["name"] for p in operation["parameters"] if p["in"] == "header" and p["required"]}
        assert headers == {"X-Internal-Service-Key", "X-Request-Id"}
        shape = operation["responses"]["200"]["content"]["application/json"]["schema"]
        if path == "resume":
            assert shape["$ref"].endswith("/ResumedBackup")
        else:
            assert {item["$ref"].split("/")[-1] for item in shape["anyOf"]} == {"ActiveBackup", "ResumedBackup"}
    assert paths["/readyz"]["get"]["responses"]["503"]["content"]["application/json"]["schema"]["$ref"].endswith("/Unavailable")
