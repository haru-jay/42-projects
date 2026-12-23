from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def task(id_, **plan):
    return {"task_node_id": id_, "title": "첫 작업", "description": "초기 명세", **plan}


def node(id_, kind="REQ", role="GUEST"):
    return {"node_id": id_, "node_type": kind, "min_role": role, "change_reason": "Bootstrap",
            "content": {"title": id_, "content_markdown": "A node"}}


def set_member(client, base, sync_headers, user="dev", role="DEVELOPER", revision=1, active=True):
    return ok(client.post(base + "/actors/sync", headers=sync_headers(), json={
        "membership_revision": revision, "actor": {"user_id": user, "display_name": "예진",
            "role": role, "is_active": active}}))


def test_task_bootstrap_from_node_task_and_proposal(client, pool_id, actor_headers, database_url):
    base = f"/internal/v1/pools/{pool_id}"
    ok(client.post(base + "/nodes", headers=actor_headers(), json=node("generic", "TASK")), 201)
    headers = actor_headers(key="task")
    request = task("explicit", work_kind="DOCUMENTATION", assignee_user_ids=["member-1"])
    first = ok(client.post(base + "/tasks", headers=headers, json=request), 201)
    assert first["planning_revision"] == 1 and first["assignees"][0]["display_name"] == "민지"
    assert first == ok(client.post(base + "/tasks", headers=headers, json=request), 201)
    proposal = ok(client.post(base + "/task-proposals", headers=actor_headers(),
                              json={"task": task("proposed"), "reason": "Split work"}), 201)
    assert proposal["status"] == "PENDING"
    decision = ok(client.post(base + f"/task-proposals/{proposal['proposal_id']}/decision",
                              headers=actor_headers(), json={"decision": "APPROVE"}))
    assert decision["status"] == "APPLIED"
    knowledge_proposal = ok(client.post(base + "/proposals", headers=actor_headers(), json={
        "operation": "CREATE_NODE", "target_node_id": "node-proposal", "base_revision": 0,
        "node_type": "TASK", "proposed_content": node("node-proposal")["content"],
        "change_reason": "Suggested task"}), 201)
    ok(client.post(base + f"/proposals/{knowledge_proposal['proposal_id']}/decision",
                   headers=actor_headers(), json={"decision": "APPROVE", "expected_current_revision": 0}))
    for id_ in ("generic", "explicit", "proposed", "node-proposal"):
        assert ok(client.get(base + f"/tasks/{id_}", headers=actor_headers()))["lifecycle"] == "OPEN"
        assert ok(client.get(base + f"/tasks/{id_}/requirements", headers=actor_headers())) == {
            "task_node_id": id_, "requirements_revision": 1, "state": "DRAFT", "binding_node_ids": []}
    failure = client.post(base + "/tasks", headers=actor_headers(), json=task("bad", assignee_user_ids=["missing"]))
    assert failure.status_code == 404
    with psycopg.connect(database_url) as db:
        assert db.execute("SELECT count(*) FROM core.knowledge_nodes WHERE pool_id=%s AND node_id='bad'",
                          (pool_id,)).fetchone() == (0,)
        assert db.execute("""
            SELECT count(*) FROM core.outbox_events
            WHERE pool_id=%s AND event_type='TASK_CHANGED' AND payload->>'task_node_id'='explicit'
        """, (pool_id,)).fetchone() == (1,)


def test_planning_snapshot_decision_and_conflict(client, pool_id, actor_headers, sync_headers):
    base = f"/internal/v1/pools/{pool_id}"
    set_member(client, base, sync_headers)
    dev = actor_headers("dev", "DEVELOPER")
    ok(client.post(base + "/tasks", headers=dev, json=task("first")), 201)
    body = {"expected_planning_revision": 1, "assignee_user_ids": ["dev"],
            "goal_node_ids": [], "due_date": "2027-01-20", "reason": "Schedule"}
    changes = [ok(client.post(base + "/tasks/first/planning-changes", headers=actor_headers(), json=body), 201)
               for _ in range(2)]
    assert all(c["status"] == "PENDING" for c in changes)
    assert ok(client.get(base + "/tasks/first", headers=dev))["due_date"] is None
    first, second = [base + f"/planning-changes/{c['change_id']}/decision" for c in changes]
    assert client.post(first, headers=dev, json={"decision": "APPROVE"}).status_code == 403
    assert ok(client.post(first, headers=actor_headers(), json={"decision": "APPROVE"}))["status"] == "APPLIED"
    assert ok(client.post(second, headers=actor_headers(), json={"decision": "APPROVE"}))["status"] == "CONFLICT"
    set_member(client, base, sync_headers, revision=2, active=False)
    current = ok(client.get(base + "/tasks/first", headers=actor_headers()))
    assert current["planning_revision"] == 2 and current["assignees"][0]["is_active"] is False
    assert current["due_date"] == body["due_date"]
    assert len(ok(client.get(base + "/planning-changes?status=CONFLICT", headers=actor_headers()))["items"]) == 1


@pytest.mark.parametrize("mode,status", [("AUTO", "APPLIED"), ("NOTIFY_ONLY", "NOTIFIED")])
def test_policy_modes(client, pool_id, actor_headers, database_url, mode, status):
    base = f"/internal/v1/pools/{pool_id}"
    policy = ok(client.get(base + "/policy", headers=actor_headers()))
    policy["policy"].update(task_creation=mode, schedule_and_assignee_change=mode)
    ok(client.put(base + "/policy", headers=actor_headers(),
                  json={"expected_revision": 1, "policy": policy["policy"]}))
    proposal = ok(client.post(base + "/task-proposals", headers=actor_headers(),
        json={"task": task("proposal"), "reason": "New work"}), 201)
    assert (proposal["status"], proposal["effective_policy_revision"]) == (status, 2)
    assert client.get(base + "/tasks/proposal", headers=actor_headers()).status_code == (200 if mode == "AUTO" else 404)
    ok(client.post(base + "/tasks", headers=actor_headers(), json=task("manual")), 201)
    plan = ok(client.post(base + "/tasks/manual/planning-changes", headers=actor_headers(), json={
        "expected_planning_revision": 1, "assignee_user_ids": [], "goal_node_ids": [], "reason": "Update"}), 201)
    assert (plan["status"], plan["policy_revision"]) == (status, 2)
    assert ok(client.get(base + "/tasks/manual", headers=actor_headers()))["planning_revision"] == (
        2 if mode == "AUTO" else 1)
    if mode == "AUTO":
        with psycopg.connect(database_url) as db:
            assert db.execute("""
                SELECT created_by, approved_by FROM core.node_revisions WHERE pool_id=%s AND node_id='proposal'
            """, (pool_id,)).fetchone() == ("member-1", "policy-applier")
            assert db.execute("""
                SELECT changed_by FROM core.task_planning_revisions
                WHERE pool_id=%s AND task_node_id='manual' AND revision=2
            """, (pool_id,)).fetchone() == ("policy-applier",)


def test_approval_conflicts_with_existing_node(client, pool_id, actor_headers):
    base = f"/internal/v1/pools/{pool_id}"
    proposal = ok(client.post(base + "/task-proposals", headers=actor_headers(),
                              json={"task": task("same"), "reason": "New"}), 201)
    ok(client.post(base + "/nodes", headers=actor_headers(), json=node("same")), 201)
    decision = ok(client.post(base + f"/task-proposals/{proposal['proposal_id']}/decision",
                              headers=actor_headers(), json={"decision": "APPROVE"}))
    assert decision["status"] == "CONFLICT"
    assert client.get(base + "/tasks/same", headers=actor_headers()).status_code == 404


def test_requirements_cas_approval_and_sealed_revision(client, pool_id, actor_headers, sync_headers, database_url):
    base = f"/internal/v1/pools/{pool_id}"
    url = base + "/tasks/first/requirements"
    ok(client.post(base + "/tasks", headers=actor_headers(), json=task("first")), 201)
    ok(client.post(base + "/nodes", headers=actor_headers(), json=node("root")), 201)
    set_member(client, base, sync_headers)
    body = {"expected_requirements_revision": 1, "state": "APPROVED",
            "binding_node_ids": ["root"], "reason": "Confirm"}
    assert client.put(url, headers=actor_headers("dev", "DEVELOPER"), json=body).status_code == 403
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(client.put, url, headers=actor_headers(), json=body) for _ in range(2)]
        assert sorted(f.result().status_code for f in futures) == [200, 409]
    current = ok(client.get(url, headers=actor_headers()))
    assert (current["requirements_revision"], current["binding_node_ids"]) == (2, ["root"])
    with psycopg.connect(database_url) as db:
        assert db.execute("""
            SELECT count(*) FROM core.outbox_events
            WHERE pool_id=%s AND event_type='REQUIREMENTS_CHANGED' AND payload->>'task_node_id'='first'
        """, (pool_id,)).fetchone() == (1,)
        with pytest.raises(psycopg.errors.RaiseException, match="sealed aggregate"):
            db.execute("INSERT INTO core.task_requirement_items VALUES (%s, 'first', 1, 'root')", (pool_id,))
        db.rollback()
        with pytest.raises(psycopg.errors.RaiseException, match="immutable fact"):
            db.execute("UPDATE core.task_planning_revisions SET revision = 8 WHERE pool_id = %s", (pool_id,))
        db.rollback()


def test_milestone_visibility_cas_and_lifecycle(client, pool_id, actor_headers, sync_headers):
    base = f"/internal/v1/pools/{pool_id}"
    headers = actor_headers()
    m = ok(client.post(base + "/milestones", headers=headers, json={"title": "Launch"}), 201)
    mid = m["milestone_id"]
    for id_ in ("private", "open"):
        ok(client.post(base + "/tasks", headers=actor_headers(), json=task(id_, milestone_id=mid, work_kind="DOCUMENTATION")), 201)
    ok(client.patch(base + "/nodes/private/access", headers=actor_headers(),
                    json={"expected_min_role": "GUEST", "min_role": "OWNER"}))
    change = {"expected_lifecycle": "OPEN", "lifecycle": "DONE", "reason": "Complete"}
    assert ok(client.post(base + "/tasks/private/lifecycle", headers=headers, json=change))["lifecycle"] == "DONE"
    assert client.post(base + "/tasks/private/lifecycle", headers=actor_headers(), json=change).status_code == 409
    set_member(client, base, sync_headers, user="guest", role="GUEST")
    guest = actor_headers("guest", "GUEST")
    assert client.get(base + "/tasks/private", headers=guest).status_code == 404
    assert [x["task_node_id"] for x in ok(client.get(base + "/tasks?limit=1", headers=guest))["items"]] == ["open"]
    visible = ok(client.get(base + "/milestones", headers=guest))["items"][0]
    assert (visible["total_tasks"], visible["completed_tasks"]) == (1, 0)
    assert ok(client.get(base + "/milestones", headers=headers))["items"][0]["completed_tasks"] == 1
    edit = {"expected_revision": 1, "title": "Ship"}
    assert ok(client.put(base + f"/milestones/{mid}", headers=headers, json=edit))["revision"] == 2
    assert client.put(base + f"/milestones/{mid}", headers=actor_headers(), json=edit).status_code == 409


def test_code_task_cannot_skip_integration_or_node_archive(client, pool_id, actor_headers):
    base = f"/internal/v1/pools/{pool_id}"
    ok(client.post(base + "/tasks", headers=actor_headers(), json=task("code")), 201)
    route = base + "/tasks/code/lifecycle"
    command = {"expected_lifecycle":"OPEN", "lifecycle":"DONE", "reason":"finish"}
    assert client.post(route, headers=actor_headers(), json=command).json()["error_code"] == "PLAN_NOT_READY"
    assert ok(client.post(route, headers=actor_headers(), json=command | {"lifecycle":"ARCHIVED"}))["lifecycle"] == "ARCHIVED"
    assert client.get(base + "/nodes/code", headers=actor_headers()).status_code == 404


def test_hidden_historical_goal_blocks_task_and_requirement_replay(client, pool_id, actor_headers, sync_headers):
    base = f"/internal/v1/pools/{pool_id}"
    set_member(client, base, sync_headers)
    dev = actor_headers("dev", "DEVELOPER", key="task")
    ok(client.post(base + "/nodes", headers=actor_headers(), json=node("root")), 201)
    request = task("task", goal_node_ids=["root"])
    ok(client.post(base + "/tasks", headers=dev, json=request), 201)
    url = base + "/tasks/task/requirements"
    req = {"expected_requirements_revision": 1, "state": "DRAFT",
           "binding_node_ids": ["root"], "reason": "Add a root"}
    ok(client.put(url, headers=dev, json=req))
    ok(client.put(url, headers=actor_headers(), json={**req, "expected_requirements_revision": 2,
                                                      "binding_node_ids": []}))
    ok(client.patch(base + "/nodes/root/access", headers=actor_headers(),
                    json={"expected_min_role": "GUEST", "min_role": "ADMIN"}))
    assert client.post(base + "/tasks", headers=dev, json=request).status_code == 404
    assert client.put(url, headers=dev, json=req).status_code == 404
    assert ok(client.get(base + "/tasks", headers=dev))["items"] == []


def test_session_can_propose_and_cannot_authorize_human_changes(client, pool_id, actor_headers):
    base = f"/internal/v1/pools/{pool_id}"
    session = {**actor_headers(), "X-Internal-Service-Key": "test-session"}
    assert client.post(base + "/tasks", headers=session, json=task("manual")).status_code == 403
    proposal = ok(client.post(base + "/task-proposals", headers=session,
        json={"task": task("suggestion"), "reason": "New work"}), 201)
    decision = base + f"/task-proposals/{proposal['proposal_id']}/decision"
    assert client.post(decision, headers=session, json={"decision": "APPROVE"}).status_code == 403
    assert ok(client.post(decision, headers=actor_headers(), json={"decision": "APPROVE"}))["status"] == "APPLIED"
    assert client.put(base + "/tasks/suggestion/requirements", headers=session, json={
        "expected_requirements_revision": 1, "state": "APPROVED", "reason": "Mark ready"}).status_code == 403
