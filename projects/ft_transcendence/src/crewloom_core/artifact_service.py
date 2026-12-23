"""Bounded calls to the configured worker artifact service."""
from hashlib import sha256
from http.client import HTTPConnection, HTTPSConnection, HTTPException
import json
from urllib.parse import quote, urlsplit
from pydantic import ValidationError

from crewloom_core.api.access import DomainError
from crewloom_core.contracts.shared_schemas import ErrorCode, SanitizedContentReceipt

MAX_BYTES = 10 * 1024 * 1024


def unavailable():
    return DomainError(503, ErrorCode.TEMPORARY_UNAVAILABLE, "Artifact storage unavailable", True)


def exchange(ctx, method, identifier, suffix, key, *, body=None, headers=None):
    if not ctx.settings.artifact_service_url or not key:
        raise unavailable()
    url = urlsplit(ctx.settings.artifact_service_url)
    if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise unavailable()
    connection_type = HTTPSConnection if url.scheme == "https" else HTTPConnection
    client = connection_type(url.hostname, url.port, timeout=5)
    path = f"{url.path.rstrip('/')}/artifact-service/v1/artifacts/{quote(identifier, safe='')}/{suffix}"
    fields = {"X-Internal-Service-Key": key.get_secret_value(), "X-Request-Id": ctx.request.headers["X-Request-Id"]}
    limit = MAX_BYTES if method == "GET" else 8192
    try:
        client.request(method, path, body=body, headers=fields | (headers or {}))
        response = client.getresponse()
        if method == "PUT" and response.status == 409:
            raise DomainError(409, ErrorCode.RESULT_CONFLICT, "Sanitized copy conflicts with an existing artifact")
        if response.status not in ((200,) if method == "GET" else (200, 201)):
            raise unavailable()
        data = response.read(limit + 1)
        if len(data) > limit:
            if method == "GET":
                raise DomainError(403, ErrorCode.SECRET_REVIEW_REQUIRED, "Artifact exceeds scan limit")
            raise unavailable()
        return data
    except (HTTPException, OSError):
        raise unavailable() from None
    finally:
        client.close()


def read_bytes(ctx, identifier, digest):
    raw = exchange(ctx, "GET", identifier, "content", ctx.settings.artifact_access_key)
    if sha256(raw).hexdigest() != digest:
        raise DomainError(403, ErrorCode.SECRET_REVIEW_REQUIRED, "Artifact integrity requires review")
    return raw


def store_copy(ctx, source, sanitized_id, project, body):
    digest = sha256(body).hexdigest()
    expected = {"artifact_id": sanitized_id, "source_artifact_id": source, "content_hash": digest, "size_bytes":len(body)}
    response = exchange(ctx, "PUT", sanitized_id, "sanitized-content", ctx.settings.artifact_sanitized_write_key,
                        body=body, headers={"Content-Type": "application/octet-stream", "X-Source-Artifact-Id":source,
                                            "X-Project-Id":project, "X-Content-Hash":digest})
    try:
        receipt = json.loads(response)
    except (ValueError, UnicodeDecodeError):
        raise unavailable() from None
    if isinstance(receipt, dict) and "pool_id" in receipt:
        try:
            confirmed = SanitizedContentReceipt.model_validate(receipt)
        except ValidationError:
            raise unavailable() from None
        if (confirmed.artifact_id, confirmed.source_artifact_id, confirmed.content_hash, confirmed.pool_id) != (
            sanitized_id, source, digest, ctx.pool_id
        ):
            raise unavailable()
    elif receipt != expected or type(receipt["size_bytes"]) is not int:
        raise unavailable()
    return digest
