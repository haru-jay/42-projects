import pytest
from pydantic import ValidationError

from crewloom_core.contracts.shared_schemas import InternalCallerHeaders, InternalServiceHeaders


SERVICE_HEADERS = {"X-Internal-Service-Key": "test-key", "X-Request-Id": "request-1"}
ACTOR_HEADERS = {
    "X-Actor-User-Id": "actor-1",
    "X-Actor-Role": "REVIEWER",
    "X-Actor-Membership-Revision": "2",
}


def test_service_headers_accept_service_identity_alone():
    parsed = InternalServiceHeaders.model_validate(SERVICE_HEADERS)

    assert parsed.model_dump(by_alias=True) == SERVICE_HEADERS


def test_delegated_call_accepts_actor_headers_from_the_wire():
    parsed = InternalCallerHeaders.model_validate(SERVICE_HEADERS | ACTOR_HEADERS)

    assert parsed.x_actor_user_id == "actor-1"
    assert parsed.x_actor_membership_revision == 2


@pytest.mark.parametrize("missing_header", ACTOR_HEADERS)
def test_delegated_call_requires_each_actor_header(missing_header):
    headers = SERVICE_HEADERS | ACTOR_HEADERS
    del headers[missing_header]

    with pytest.raises(ValidationError) as error:
        InternalCallerHeaders.model_validate(headers)

    assert error.value.errors()[0]["loc"] == (missing_header,)
    assert error.value.errors()[0]["type"] == "missing"
