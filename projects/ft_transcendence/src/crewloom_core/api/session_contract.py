"""OpenAPI metadata for service credentials and the shared domain error envelope."""

from crewloom_core.contracts.shared_schemas import ErrorResponse


def error_responses(*statuses):
    return {status: {"model": ErrorResponse} for status in statuses}


def service_headers(caller, *, keyed=False, delegated=False):
    names = ["X-Internal-Service-Key", "X-Request-Id"]
    if keyed:
        names.append("Idempotency-Key")
    if delegated:
        names.extend(("X-Actor-User-Id", "X-Actor-Role", "X-Actor-Membership-Revision"))
    return {
        "x-crewloom-service": caller,
        "parameters": [
            {"name": name, "in": "header", "required": True, "schema": {"type": "string"}}
            for name in names
        ],
    }
