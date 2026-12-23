from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import psycopg
import pytest


@pytest.fixture
def stream(client, pool_id, actor_headers):
    base = f"/internal/v1/pools/{pool_id}"
    def fetch(cursor=None, limit=50, *, actor=None, service="test-backend"):
        params = {"limit": limit}
        if cursor is not None:
            params["cursor"] = cursor
        headers = actor_headers(**(actor or {})) | {"X-Internal-Service-Key": service}
        return client.get(base + "/events/visible", headers=headers, params=params)
    return fetch


def ok(response, code=200):
    assert response.status_code == code, response.text
    return response.json()


def member(client, pool_id, sync_headers, user, role, revision=1):
    return ok(client.post(f"/internal/v1/pools/{pool_id}/actors/sync", headers=sync_headers(), json={
        "membership_revision": revision, "actor": {"user_id": user, "display_name": user, "role": role}
    }))


def node(client, pool_id, actor_headers, identifier, min_role="GUEST"):
    return ok(client.post(f"/internal/v1/pools/{pool_id}/nodes", headers=actor_headers(), json={
        "node_id": identifier, "node_type": "REQ", "min_role": min_role, "change_reason": "initial",
        "content": {"title": identifier, "content_markdown": ""}
    }), 201)


def test_events_scan_across_hidden_resources_without_revealing_count(
        stream, client, pool_id, actor_headers, sync_headers):
    member(client, pool_id, sync_headers, "reader", "GUEST")
    reader = {"user": "reader", "role": "GUEST"}
    base = ok(stream(actor=reader))
    assert base["events"] == [] and not base["has_more"]
    ids = []
    for name, role in [("hidden1", "OWNER"), ("first", "GUEST"), ("hidden2", "ADMIN"), ("last", "GUEST")]:
        node(client, pool_id, actor_headers, name, role)
        if role == "GUEST":
            ids.append(name)
    page = ok(stream(base["next_cursor"], limit=1, actor=reader, service="test-session"))
    assert [e["subject_id"] for e in page["events"]] == ids[:1] and page["has_more"]
    last = ok(stream(page["next_cursor"], limit=1, actor=reader))
    assert [e["subject_id"] for e in last["events"]] == ids[1:] and not last["has_more"]
    node(client, pool_id, actor_headers, "hidden3", "ADMIN")
    none = ok(stream(last["next_cursor"], limit=1, actor=reader))
    assert none["events"] == [] and not none["has_more"]
    assert not {"pool_revision", "delivery_seq", "total_count"}.intersection(none)
    replay = ok(stream(base["next_cursor"], actor=reader))
    assert [e["notification_id"] for e in replay["events"]] == [
        page["events"][0]["notification_id"], last["events"][0]["notification_id"]
    ]
    assert ok(stream(actor=reader))["events"] == []


def test_model_event_does_not_publish_secret_shaped_subject(stream, client, pool_id, actor_headers):
    start = ok(stream(service="test-session"))["next_cursor"]
    identifier = "ghp_" + "exampletokenvalue"
    node(client, pool_id, actor_headers, identifier)
    result = stream(start, service="test-session")
    assert (result.status_code, result.json()["error_code"]) == (403, "SECRET_REVIEW_REQUIRED")
    assert identifier not in result.text


def test_node_access_signal_is_anonymous_and_proposal_visibility_is_current(
        stream, client, pool_id, actor_headers, sync_headers):
    base = f"/internal/v1/pools/{pool_id}"
    member(client, pool_id, sync_headers, "reader", "GUEST")
    guest = {"user": "reader", "role": "GUEST"}
    node(client, pool_id, actor_headers, "source")
    node(client, pool_id, actor_headers, "other")
    cursor = ok(stream(actor=guest))["next_cursor"]
    draft = ok(client.post(base + "/proposals", headers=actor_headers(), json={
        "operation": "CREATE_NODE", "target_node_id": "sensitive-draft", "node_type": "REQ", "base_revision": 0,
        "source_node_ids": ["source"], "proposed_content": {"title": "sensitive", "content_markdown": ""},
        "change_reason": "derive",
    }), 201)
    for identifier in ("source", "other"):
        ok(client.patch(base + "/nodes/" + identifier + "/access", headers=actor_headers(), json={
            "expected_min_role": "GUEST", "min_role": "ADMIN"
        }))
    page = ok(stream(cursor, limit=1, actor=guest))
    assert len(page["events"]) == 1 and not page["has_more"]
    event = page["events"][0]
    assert event["signal_kind"] == "ACCESS_REFRESH_REQUIRED" and event["invalidate_cursors"]
    assert event["subject_id"] is None
    assert draft["proposal_id"] not in str(page)
    node(client, pool_id, actor_headers, "next")
    assert ok(stream(page["next_cursor"], actor=guest))["events"][0]["subject_id"] == "next"


def test_cursor_is_bound_to_current_actor_membership_and_pool(
        stream, client, pool_id, actor_headers, sync_headers, pool_body, provisioning_headers):
    member(client, pool_id, sync_headers, "a", "GUEST")
    member(client, pool_id, sync_headers, "b", "GUEST")
    actor = {"user": "a", "role": "GUEST"}
    start = ok(stream(actor=actor))["next_cursor"]
    modified = ("A" if start[0] != "A" else "B") + start[1:]
    for cursor, actor_arg in [(modified, actor), (start, actor | {"user": "b"})]:
        error = stream(cursor, actor=actor_arg)
        assert (error.status_code, error.json()["error_code"]) == (409, "CURSOR_EXPIRED")
    member(client, pool_id, sync_headers, "b", "DEVELOPER", 2)
    assert ok(stream(start, actor=actor))["events"] == []
    member(client, pool_id, sync_headers, "a", "DEVELOPER", 2)
    assert stream(start, actor=actor).json()["error_code"] == "ACTOR_CONTEXT_STALE"
    current = stream(start, actor={"user": "a", "role": "DEVELOPER", "revision": 2})
    assert (current.status_code, current.json()["error_code"]) == (409, "CURSOR_EXPIRED")
    second = ok(client.post("/internal/v1/pools", headers=provisioning_headers | {"Idempotency-Key": "other"},
                            json=pool_body | {"project_id": "other"}), 201)
    owner_cursor = ok(stream())["next_cursor"]
    blocked = client.get(f"/internal/v1/pools/{second['pool_id']}/events/visible", headers=actor_headers(),
                         params={"cursor": owner_cursor})
    assert (blocked.status_code, blocked.json()["error_code"]) == (409, "CURSOR_EXPIRED")


def test_concurrent_polls_assign_only_committed_events_once(
        stream, client, pool_id, database_url, actor_headers):
    cursor = ok(stream())["next_cursor"]
    node(client, pool_id, actor_headers, "persisted")
    with psycopg.connect(database_url) as db:
        with pytest.raises(RuntimeError), db.transaction():
            db.execute("""
                INSERT INTO core.outbox_events (pool_id,pool_revision,event_type,payload)
                VALUES (%s,1,'POLICY_CHANGED','{}')
            """, (pool_id,))
            raise RuntimeError("rolled back")
    barrier = Barrier(3)
    def poll(_):
        barrier.wait(timeout=5)
        return ok(stream(cursor))
    with ThreadPoolExecutor(max_workers=3) as workers:
        results = list(workers.map(poll, range(3)))
    assert [r["events"] for r in results] == [results[0]["events"]] * 3
    assert [e["subject_id"] for e in results[0]["events"]] == ["persisted"]
    with psycopg.connect(database_url) as db:
        assert db.execute("""
            SELECT count(*),count(DISTINCT delivery_seq),max(delivery_seq)
            FROM core.outbox_events WHERE pool_id=%s
        """, (pool_id,)).fetchone() == (1, 1, 1)
        db.execute("DELETE FROM core.outbox_events WHERE pool_id=%s AND delivery_seq=1", (pool_id,))
    expired = stream(cursor)
    assert (expired.status_code, expired.json()["error_code"]) == (409, "CURSOR_EXPIRED")


def test_task_suggestions_use_the_same_live_goal_visibility_as_the_detail_api(
        stream, client, pool_id, actor_headers, sync_headers):
    base = f"/internal/v1/pools/{pool_id}"
    member(client, pool_id, sync_headers, "developer", "DEVELOPER")
    developer = {"user": "developer", "role": "DEVELOPER"}
    node(client, pool_id, actor_headers, "private-goal", "ADMIN")
    cursor = ok(stream(actor=developer))["next_cursor"]
    private = ok(client.post(base + "/task-proposals", headers=actor_headers(), json={
        "task": {"task_node_id": "hidden-task", "title": "secret", "description": "",
                 "goal_node_ids": ["private-goal"]}, "reason": "derived"
    }), 201)
    public = ok(client.post(base + "/task-proposals", headers=actor_headers(), json={
        "task": {"task_node_id": "public-task", "title": "open", "description": ""}, "reason": "requested"
    }), 201)
    result = ok(stream(cursor, actor=developer))
    assert [e["subject_id"] for e in result["events"]] == [public["proposal_id"]]
    assert private["proposal_id"] not in str(result)
