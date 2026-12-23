import json
from uuid import uuid4

import pytest


@pytest.fixture
def pool_body():
    return {
        "org_id": f"org-{uuid4()}",
        "project_id": "first-project",
        "project_name": "프로젝트",
        "initial_members": [
            {"user_id": "member-1", "display_name": "민지", "role": "OWNER"}
        ],
    }


@pytest.fixture
def provisioning_headers(monkeypatch, tmp_path, pool_body):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CORE_DATABASE_URL", raising=False)
    monkeypatch.setenv("CORE_SERVICE_KEY_PROVISIONING", "local-test-key")
    monkeypatch.setenv("CORE_PROVISIONING_ORG_IDS", json.dumps([pool_body["org_id"]]))
    return {
        "X-Internal-Service-Key": "local-test-key",
        "X-Request-Id": "request-1",
        "Idempotency-Key": "create-project",
    }
