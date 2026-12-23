from uuid import uuid4


def test_pool_discovery_checks_each_current_membership(client, pool_id, sync_headers, actor_headers):
    user = str(uuid4())
    headers = actor_headers(user=user, role="DEVELOPER")
    url = f"/internal/v1/pools/{pool_id}/actors/sync"
    actor = {"user_id":user, "display_name":"팀원", "role":"DEVELOPER"}
    def discover():
        return [row["pool_id"] for row in client.get("/internal/v1/pools", headers=headers).json()["items"]]
    assert discover() == []
    assert client.post(url, headers=sync_headers(), json={"actor":actor,"membership_revision":1}).is_success
    assert discover() == [pool_id]
    assert client.post(url, headers=sync_headers(), json={"actor":actor | {"is_active":False},"membership_revision":2}).is_success
    assert discover() == []


def test_sync_is_monotonic_and_same_revision_conflict(client, pool_id, sync_headers):
    url = f"/internal/v1/pools/{pool_id}/actors/sync"
    actor = {"user_id": "second", "display_name": "민지", "role": "REVIEWER"}
    def sync(revision, **updates):
        return client.post(url, headers=sync_headers(), json={"membership_revision": revision, "actor": actor | updates})
    first = sync(2)
    assert first.status_code == 200, first.text
    assert first.json()["applied"] is True
    assert sync(2).json()["applied"] is False
    assert sync(2, role="ADMIN").json()["error_code"] == "REVISION_CONFLICT"
    assert sync(3, is_active=False).json()["applied"] is True
    stale = sync(1)
    assert stale.json()["stored_revision"] == 3
    assert stale.json()["actor"]["is_active"] is False


def test_delegation_checks_current_revision_and_role_before_replay(client, pool_id, sync_headers, actor_headers):
    base = f"/internal/v1/pools/{pool_id}"
    assert client.get(base + "/policy", headers=actor_headers(revision=2)).json()["error_code"] == "MEMBERSHIP_NOT_SYNCED"
    assert client.get(base + "/policy", headers=actor_headers(role="GUEST")).status_code == 403
    policy = client.get(base + "/policy", headers=actor_headers()).json()
    request = {"expected_revision": 1, "policy": policy["policy"]}
    first = client.put(base + "/policy", json=request, headers=actor_headers(key="policy"))
    assert first.status_code == 200, first.text
    actor = {"user_id": "member-1", "display_name": "민지", "role": "GUEST"}
    assert client.post(base + "/actors/sync", headers=sync_headers(), json={"membership_revision": 2, "actor": actor}).status_code == 200
    stale = client.put(base + "/policy", json=request, headers=actor_headers(key="policy"))
    assert stale.status_code == 403 and stale.json()["error_code"] == "ACTOR_CONTEXT_STALE"
    assert client.put(base + "/policy", json=request, headers=actor_headers(role="GUEST", revision=2, key="policy")).status_code == 403
