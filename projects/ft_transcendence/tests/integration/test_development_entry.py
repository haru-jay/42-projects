"""First development session through the backend's delegated core HTTP contract."""
from uuid import uuid4

from crewloom_core.contracts.shared_schemas import ContextPackResponse, canonical_hash


def test_model_tools_receive_sanitized_node_reads(client, pool_id, actor_headers):
    base = f"/internal/v1/pools/{pool_id}/nodes"
    node = {"node_id":"C-auth", "node_type":"CONTRACT", "change_reason":"Initial",
            "content":{"title":"Example","content_markdown":"token=sensitive-test-value"}}
    assert client.post(base, headers=actor_headers(), json=node).status_code == 201
    for override in [{"X-Internal-Service-Key":"test-session"}, {"X-Model-Output":"1"}]:
        for path in [base, base + "/C-auth"]:
            response = client.get(path, headers=actor_headers() | override)
            assert response.status_code == 200 and "sensitive-test-value" not in response.text
        assert client.post(base, headers=actor_headers() | override, json=node).status_code == 403
    human = client.get(base + "/C-auth", headers=actor_headers()).json()["content"]
    assert human["content_markdown"] == node["content"]["content_markdown"]


def test_web_and_local_mcp_receive_equivalent_development_context(
    client, pool_body, provisioning_headers, sync_headers, actor_headers
):
    created = client.post("/internal/v1/pools", headers=provisioning_headers, json=pool_body)
    assert created.status_code == 201, created.text
    root = f"/internal/v1/pools/{created.json()['pool_id']}"

    developer = {"user_id": "dev-2", "display_name": "개발자", "role": "DEVELOPER"}
    synced = client.post(root + "/actors/sync", headers=sync_headers(), json={
        "membership_revision": 1, "actor": developer,
    })
    assert synced.status_code == 200 and synced.json()["applied"]
    def delegate():
        return actor_headers(user=developer["user_id"], role=developer["role"])

    guideline = client.post(root + "/nodes", headers=actor_headers(), json={
        "node_id": "C-export", "node_type": "CONTRACT", "min_role": "DEVELOPER",
        "content": {"title": "내보내기 형식", "content_markdown": "내보낸 문서는 UTF-8로 저장한다."},
        "change_reason": "첫 작업의 기준을 작성",
    })
    assert guideline.status_code == 201, guideline.text
    task = client.post(root + "/tasks", headers=actor_headers(), json={
        "task_node_id": "T-export", "title": "문서 내보내기", "description": "텍스트 다운로드를 제공한다.",
        "assignee_user_ids": [developer["user_id"]],
    })
    assert task.status_code == 201 and task.json()["assignees"][0]["user_id"] == developer["user_id"]
    requirements_path = root + "/tasks/T-export/requirements"
    initial = client.get(requirements_path, headers=delegate())
    assert initial.status_code == 200 and initial.json() == {
        "task_node_id": "T-export", "requirements_revision": 1, "state": "DRAFT", "binding_node_ids": [],
    }
    requirements = client.put(requirements_path, headers=delegate(), json={
        "expected_requirements_revision": 1, "binding_node_ids": ["C-export"], "state": "DRAFT",
        "reason": "내보내기 명세 연결",
    })
    assert requirements.status_code == 200 and requirements.json()["requirements_revision"] == 2

    # The two client adapters use the same authenticated core endpoint and wire schema.
    web = delegate() | {"X-Internal-Service-Key": "test-session"}
    mcp = delegate()
    sessions = []
    for headers in (web, mcp):
        body = {"task_node_id": "T-export", "session_id": str(uuid4())}
        compiled = client.post(root + "/context-packs/compile", headers=headers, json=body)
        assert compiled.status_code == 201, compiled.text
        pack = ContextPackResponse.model_validate(compiled.json())
        assert (pack.session_id, pack.requirements_state, pack.pack_purpose) == (body["session_id"], "DRAFT", "DEVELOPMENT")
        assert [(item.node_id, item.locked_revision, item.binding) for item in pack.locked_items] == [("C-export", 1, True)]
        assert pack.locked_items[0].content.content_markdown == guideline.json()["content"]["content_markdown"]
        assert pack.content_hash == canonical_hash(compiled.json()["locked_items"])
        sessions.append((headers, body, pack))
    web_pack, mcp_pack = (session[2] for session in sessions)
    assert web_pack.pack_id != mcp_pack.pack_id
    assert web_pack.binding_manifest_hash == mcp_pack.binding_manifest_hash
    assert web_pack.content_hash == mcp_pack.content_hash

    removed = client.post(root + "/actors/sync", headers=sync_headers(), json={
        "membership_revision": 2, "actor": developer | {"is_active": False},
    })
    assert removed.status_code == 200 and removed.json()["applied"]
    for headers, body, pack in sessions:
        headers = headers | {"X-Actor-Membership-Revision": "2"}
        for result in (
            client.get(root + f"/context-packs/{pack.pack_id}", headers=headers),
            client.get(root + "/context-packs/restore", headers=headers, params=body),
            client.post(root + "/context-packs/compile", headers=headers, json=body),
        ):
            assert (result.status_code, result.json()["error_code"]) == (403, "FORBIDDEN")
