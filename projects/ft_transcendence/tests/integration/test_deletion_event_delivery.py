import json
from uuid import uuid4

from .phase_b import ok, service_headers
from . import service_scopes
from .test_deletions import deletion


def test_scoped_service_can_resume_delivery_after_a_pool_starts_draining(
    deletion, client, pool_id, actor_headers, monkeypatch, api
):
    base, create, _ = deletion
    grants = {
        "events": {"key": "test-events", "capabilities": ["event-consumer"], "pool_ids": [pool_id]},
        "other": {"key": "test-other", "capabilities": ["event-consumer"], "pool_ids": [str(uuid4())]},
    }
    monkeypatch.setenv("CORE_PHASE_B_CREDENTIALS", json.dumps(grants))
    service_scopes.assign(pool_id, "phase-b:events")
    old = ok(client.get(base + "/events", headers=service_headers("events")))
    did = ok(create(), 202)["deletion_id"]
    url = base + f"/events?after={old['next_cursor']}&limit=1"
    first = ok(client.get(url, headers=service_headers("events")))
    assert first["events"][0]["data"]["resource_id"] == did
    assert first["events"][0]["data"]["event_type"] == "POOL_DELETION_CHANGED"
    assert first == ok(client.get(url, headers=service_headers("events")))
    assert not first["has_more"]
    assert not ok(
        client.get(base + f"/events?after={first['next_cursor']}", headers=service_headers("events"))
    )["events"]
    for headers in (
        actor_headers(),
        service_headers("other"),
        service_headers("events") | {"X-Actor-User-Id": "member-1"},
    ):
        assert client.get(url, headers=headers).status_code == 403
