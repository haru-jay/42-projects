from importlib.resources import files
import re
from uuid import uuid4

import psycopg


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def test_task_text_inherits_goal_acl_across_node_task_artifact_and_pack_apis(
        client, pool_id, database_url, actor_headers, sync_headers):
    base = f"/internal/v1/pools/{pool_id}"
    ok(client.post(base + "/actors/sync", headers=sync_headers(), json={
        "membership_revision": 1, "actor": {"user_id": "dev", "display_name": "Dev", "role": "DEVELOPER"}
    }))
    dev = actor_headers("dev", "DEVELOPER")
    def post(path, body, status=201, headers=None):
        return ok(client.post(base + path, headers=headers or actor_headers(), json=body), status)
    def read(path):
        return client.get(base + path, headers=dev)
    def node(identifier, level="GUEST"):
        return post("/nodes", {"node_id": identifier, "node_type": "REQ", "min_role": level,
                               "content": {"title": identifier, "content_markdown": ""}, "change_reason": "init"})
    node("goal")
    task = {"task_node_id": "Alpha", "title": "restricted design", "description": "derived details",
            "goal_node_ids": ["goal"]}
    post("/tasks", task, headers=dev)
    post("/tasks", task | {"task_node_id": "Beta", "goal_node_ids": ["Alpha"]})
    post("/tasks", task | {"task_node_id": "Parent", "goal_node_ids": []})
    ok(client.put(base + "/tasks/Parent/requirements", headers=actor_headers(), json={
        "expected_requirements_revision": 1, "state": "DRAFT", "binding_node_ids": ["Beta"], "reason": "dependency"
    }))
    pack = post("/context-packs/compile", {"task_node_id": "Parent", "session_id": "web"},
                headers=actor_headers("dev", "DEVELOPER"))
    assert {i["node_id"] for i in pack["locked_items"]} == {"Beta"}
    artifact = str(uuid4())
    with psycopg.connect(database_url) as db:
        db.execute("""
            INSERT INTO core.artifact_catalog (artifact_id,pool_id,content_digest,storage_reference,kind,
                redaction_state,created_by) VALUES (%s,%s,%s,'fixture','SOURCE','CLEAN','worker')
        """, (artifact, pool_id, "a"*64))
        db.execute("INSERT INTO core.artifact_documents VALUES (%s,'Beta','dev','DEVELOPER')", (artifact,))
    assert read("/artifacts/" + artifact).status_code == 200

    ok(client.patch(base + "/nodes/goal/access", headers=actor_headers(),
                    json={"expected_min_role": "GUEST", "min_role": "ADMIN"}))
    for path in ["/nodes/Alpha", "/nodes/Beta?revision=1", "/nodes/Beta/revisions", "/tasks/Alpha",
                 "/tasks/Beta/requirements", "/tasks/Parent/requirements", "/artifacts/" + artifact]:
        assert read(path).status_code == 404
    assert read("/nodes?query=restricted%20design").json()["total_count"] == 1  # only unrelated Parent
    assert read("/context-packs/" + pack["pack_id"]).json()["error_code"] == "REQUIRED_CONTEXT_FORBIDDEN"
    assert client.post(base + "/tasks", headers=dev, json=task).status_code == 404
    target = ok(client.get(base + "/nodes/Beta", headers=actor_headers()))
    assert target["min_role"] == "ADMIN"
    drop = client.patch(base + "/nodes/Beta/access", headers=actor_headers(),
                        json={"expected_min_role": "ADMIN", "min_role": "GUEST"})
    assert drop.status_code == 409
    post("/nodes/goal/archive", {"expected_current_revision": 1, "reason": "retire"}, status=200)
    for path in ["/nodes/Alpha", "/nodes/Beta", "/tasks/Beta/requirements", "/artifacts/" + artifact]:
        assert client.get(base + path, headers=actor_headers()).status_code == 404
    visible = ok(client.get(base + "/nodes?include_archived=true", headers=actor_headers()))["items"]
    assert "Beta" not in {r["node_id"] for r in visible}


def test_task_proposal_preserves_intake_floor_after_milestone_source_is_lowered(
        client, pool_id, actor_headers, sync_headers):
    base = f"/internal/v1/pools/{pool_id}"
    ok(client.post(base + "/actors/sync", headers=sync_headers(), json={
        "membership_revision": 1, "actor": {"user_id": "guest", "display_name": "Guest", "role": "GUEST"}
    }))
    guest = actor_headers("guest", "GUEST")
    ok(client.post(base + "/nodes", headers=actor_headers(), json={
        "node_id": "secret", "node_type": "REQ", "min_role": "ADMIN",
        "content": {"title": "Confidential", "content_markdown": ""}, "change_reason": "init"
    }), 201)
    milestone = ok(client.post(base + "/milestones", headers=actor_headers(),
                               json={"title": "Release", "goal_node_ids": ["secret"]}), 201)
    proposal = ok(client.post(base + "/task-proposals", headers=actor_headers(), json={
        "task": {"task_node_id": "planned", "title": "Derived text", "description": "Private",
                 "milestone_id": milestone["milestone_id"]}, "reason": "derived"
    }), 201)
    ok(client.patch(base + "/nodes/secret/access", headers=actor_headers(),
                    json={"expected_min_role": "ADMIN", "min_role": "GUEST"}))
    assert ok(client.get(base + "/task-proposals", headers=guest))["items"] == []
    ok(client.post(base + "/task-proposals/" + proposal["proposal_id"] + "/decision", headers=actor_headers(),
                   json={"decision": "APPROVE", "comment": "reviewed"}))
    assert client.get(base + "/nodes/planned", headers=guest).status_code == 404
    assert ok(client.get(base + "/nodes/planned", headers=actor_headers()))["min_role"] == "ADMIN"


def test_008_backfills_preexisting_007_tasks_and_sources(database_url):
    scripts = sorted(files("crewloom_core.db").joinpath("migrations").iterdir(), key=lambda p: p.name)
    with psycopg.connect(database_url) as db, db.transaction(force_rollback=True):
        # Use a session-private schema so all historical DDL can run without
        # changing any other test's migrated core schema.
        db.execute("CREATE TEMP TABLE migration_fixture(init boolean)")
        db.execute("SET LOCAL search_path TO pg_temp,pg_catalog")
        def apply(script):
            ddl = script.read_text(encoding="utf-8").replace("core.", "pg_temp.")
            # PostgreSQL excludes a temporary schema from implicit function lookup.
            ddl = re.sub(r"EXECUTE FUNCTION (?!pg_temp\.)", "EXECUTE FUNCTION pg_temp.", ddl)
            db.execute(ddl)
        for script in scripts[:7]:
            apply(script)
        pid = uuid4()
        db.execute("""
            INSERT INTO knowledge_pools (pool_id,org_id,project_id,project_name,automation_policy)
            VALUES (%s,'old','project','old','{}')
        """, (pid,))
        for name, kind, role in [("goal","REQ","ADMIN"), ("old-task","TASK","GUEST")]:
            db.execute("INSERT INTO knowledge_nodes (pool_id,node_id,node_type,current_revision,min_role) VALUES (%s,%s,%s,1,%s)",
                       (pid, name, kind, role))
        db.execute("INSERT INTO tasks (pool_id,task_node_id,work_kind) VALUES (%s,'old-task','CODE')", (pid,))
        db.execute("""
            INSERT INTO task_planning_revisions
                (pool_id,task_node_id,revision,description,assignee_user_ids,goal_node_ids,changed_by)
            VALUES (%s,'old-task',1,'old','[]','["goal"]','historical')
        """, (pid,))
        apply(scripts[7])
        assert db.execute("SELECT min_role,archived FROM node_visibility WHERE node_id='old-task'").fetchone() == (
            "ADMIN",False
        )
        db.execute("UPDATE knowledge_nodes SET archived=true WHERE node_id='goal'")
        assert db.execute("SELECT min_role,archived FROM node_visibility WHERE node_id='old-task'").fetchone() == (
            None,True
        )
