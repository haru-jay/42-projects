"""Projection behavior through the delegated service API."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from .phase_b import ok


def node(api, name, kind="REQ", *, minimum="GUEST", **content):
    return ok(
        api(
            "POST",
            "/nodes",
            {
                "node_id": name,
                "node_type": kind,
                "min_role": minimum,
                "content": {"title": name, "content_markdown": "", **content},
                "change_reason": f"Created {name}",
            },
        ),
        201,
    )


def test_canvas_context_layout_cas_and_permission_change(api, actor_headers):
    node(api, "B", "USERFLOW")
    node(api, "secret-screen", "USERFLOW", minimum="OWNER")
    node(api, "contract", "CONTRACT")
    node(
        api,
        "A",
        "USERFLOW",
        flow_transitions={
            "next_branches": [
                {"condition": "continue", "target_uf_node_id": "B", "contract_node_id": "contract"},
                {"condition": "private branch", "target_uf_node_id": "secret-screen"},
            ]
        },
    )
    node(api, "requirement", relations=[{"relation_type": "TARGETS", "target_node_id": "A"}])
    ok(
        api(
            "POST",
            "/tasks",
            {
                "task_node_id": "task",
                "title": "Do",
                "description": "",
                "assignee_user_ids": ["member-1"],
                "goal_node_ids": ["A"],
            },
        ),
        201,
    )
    reader = actor_headers("reviewer", "REVIEWER")
    canvas = ok(api("GET", "/views/userflow-canvas", headers=reader))
    cards = {item["node_id"]: item for item in canvas["nodes"]}
    assert set(cards) == {"A", "B"}
    assert [(edge["source_node_id"], edge["target_node_id"]) for edge in canvas["edges"]] == [("A", "B")]
    assert [x["node_id"] for x in cards["A"]["zoom_level_2"]["contracts"]] == ["contract"]
    assert [x["node_id"] for x in cards["A"]["zoom_level_2"]["requirements"]] == ["requirement"]
    assert cards["A"]["tasks"][0]["task_node_id"] == "task"
    assert cards["A"]["zoom_level_2"]["tasks"][0]["assignees"] == cards["A"]["assignees"]
    assert ok(api("GET", "/nodes/B/userflow-context"))["incoming"] == [{"node_id": "A", "revision": 1}]
    assert "private branch" not in api("GET", "/nodes/A/userflow-context", headers=reader).text
    url = "/views/userflow-canvas/layout"
    patch = {"expected_layout_revision": canvas["layout_revision"], "positions": {"A": {"x": 2, "y": -3}}}
    other_cursor = ok(api("GET", "/events/visible"))["next_cursor"]
    assert (
        api(
            "PATCH", url, patch | {"positions": {"secret-screen": {"x": 1, "y": 2}}}, headers=reader
        ).status_code
        == 404
    )
    with ThreadPoolExecutor(2) as workers:
        responses = list(
            workers.map(lambda key: api("PATCH", url, patch, reviewer=True, key=key), ["one", "two"])
        )
    assert sorted(response.status_code for response in responses) == [200, 409]
    moved = next(response.json() for response in responses if response.status_code == 200)
    assert moved["layout_revision"] == canvas["layout_revision"] + 1
    assert moved["nodes"][0]["position"] == {"x": 2.0, "y": -3.0}
    assert moved["nodes"][0]["revision"] == 1
    notified = ok(api("GET", "/events/visible?cursor=" + other_cursor))
    assert ("KNOWLEDGE", "A") in [(item["topic"], item["subject_id"]) for item in notified["events"]]
    ok(api("PATCH", "/nodes/A/access", {"expected_min_role": "GUEST", "min_role": "OWNER"}))
    winner = "one" if responses[0].status_code == 200 else "two"
    assert api("PATCH", url, patch, reviewer=True, key=winner).status_code == 404
    assert ok(api("GET", "/nodes/B/userflow-context", headers=reader))["incoming"] == []


def test_graph_truncation_and_domino_traversal_apply_visibility_first(api):
    node(api, "source")
    node(
        api,
        "hidden-bridge",
        minimum="OWNER",
        relations=[{"relation_type": "TARGETS", "target_node_id": "source"}],
    )
    node(api, "public-end", relations=[{"relation_type": "TARGETS", "target_node_id": "hidden-bridge"}])
    graph = ok(api("GET", "/views/knowledge-graph?limit=2", reviewer=True))
    assert graph["truncated"] is False
    assert {x["node_id"] for x in graph["nodes"]} == {"source", "public-end"}
    assert {x["node_id"] for x in graph["timeline"]} == {"source", "public-end"}
    assert graph["edges"] == [] and graph["coverage"] == "SEMANTIC_ONLY"
    assert ok(api("GET", "/views/knowledge-graph?limit=1", reviewer=True))["truncated"] is True
    assert api("GET", "/views/domino?node_id=hidden-bridge", reviewer=True).status_code == 404
    impact = ok(api("GET", "/views/domino?node_id=source", reviewer=True))
    assert [x["stage"] for x in impact["columns"]] == [0, 1, 2, 3]
    assert [[i["node_id"] for i in c["items"]] for c in impact["columns"]] == [["source"], [], [], []]


def test_board_separates_writer_capability_from_verified_evidence(api, approved_review, database_url):
    import psycopg

    stamp = approved_review["original_verification_stamp"]
    with psycopg.connect(database_url) as db:
        db.execute(
            "UPDATE core.repositories SET capabilities=capabilities-'REF_CAS' WHERE repository_id=%s",
            (stamp["repository_id"],),
        )
    item = ok(api("GET", "/views/task-board"))["tasks"][0]
    assert item["verification_state"] == "VERIFIED"
    assert not item["merge_eligible"] and "CAPABILITY_UNAVAILABLE" in item["blocking_reasons"]


def test_board_and_domino_are_derived_from_approved_evidence(api, approved_review):
    board = ok(api("GET", "/views/task-board"))["tasks"]
    assert len(board) == 1
    item = board[0]
    assert (
        item["context_status"],
        item["plan_status"],
        item["verification_state"],
        item["review_decision"],
        item["approval_valid"],
    ) == ("CURRENT", "APPROVED", "VERIFIED", "APPROVED", True)
    assert item["merge_eligible"] is approved_review["integration_ready"]
    assert (item["required_criteria"], item["verified_criteria"]) == (1, 1)
    domino = ok(api("GET", "/views/domino?node_id=contract"))
    assert domino["policy"]["category"] == "module_contract_change"
    direct, task, action = [col["items"] for col in domino["columns"][1:]]
    assert [x["node_id"] for x in direct] == ["root"]
    assert [(x["node_id"], x["impact"]) for x in task] == [("task", "BINDING_CHANGE")]
    assert any(x["task_node_ids"] == ["task"] and x["required_check_ids"] == ["auto"] for x in action)


def test_board_first_pack_needs_no_plan(api):
    ok(api("POST", "/tasks", {"task_node_id": "task", "title": "Plan work", "description": ""}), 201)
    pack = ok(api("POST", "/context-packs/compile", {"task_node_id": "task", "session_id": "one"}), 201)
    item = ok(api("GET", "/views/task-board"))["tasks"][0]
    assert [
        item[k]
        for k in (
            "context_status",
            "requirements_state",
            "plan_status",
            "verification_state",
            "review_decision",
            "approval_valid",
            "merge_eligible",
        )
    ] == ["CURRENT", "DRAFT", "MISSING", "UNVERIFIED", "NONE", False, False]
    assert item["blocking_reasons"] == ["PLAN_NOT_READY"]
    assert ok(api("GET", "/views/task-board", reviewer=True))["tasks"][0]["context_status"] == "MISSING"
    assert ok(api("GET", f"/context-packs/{pack['pack_id']}/status"))["binding_current"]


def test_private_pack_reference_edges_require_the_original_pack_to_remain_readable(api):
    node(api, "binding")
    node(api, "public-reference")
    ok(api("POST", "/tasks", {"task_node_id": "task", "title": "Work", "description": ""}), 201)
    ok(
        api(
            "PUT",
            "/tasks/task/requirements",
            {
                "expected_requirements_revision": 1,
                "state": "APPROVED",
                "binding_node_ids": ["binding"],
                "reason": "Bind",
            },
        )
    )
    ok(
        api(
            "POST",
            "/context-packs/compile",
            {"task_node_id": "task", "session_id": "web", "reference_node_ids": ["public-reference"]},
            reviewer=True,
        ),
        201,
    )

    def references():
        return [
            e
            for e in ok(api("GET", "/views/knowledge-graph", reviewer=True))["edges"]
            if e["relation_type"] == "REFERENCES"
        ]

    assert [e["target_node_id"] for e in references()] == ["public-reference"]
    ok(api("PATCH", "/nodes/binding/access", {"expected_min_role": "GUEST", "min_role": "OWNER"}))
    assert references() == []


def test_snapshot_graph_requires_authorized_source_and_never_joins_archived_history(
    api, suite_definition, pool_id, monkeypatch
):
    from crewloom_core.contracts.shared_schemas import canonical_hash
    from .test_analysis import finding, run, snapshot, stub
    from .test_rag import config

    repo = suite_definition["repository_id"]
    data = snapshot(api, repo)
    ok(config(api))
    stub(monkeypatch, finding("src/export.py:2", "MATCH"))
    ok(api("POST", "/drift-analyses", data), 202)
    run(pool_id)
    graph = ok(api("GET", "/views/knowledge-graph"))
    assert (graph["coverage"], graph["source_commit_sha"]) == ("CHANGED_FILES", "b" * 40)
    assert any(e["provenance"] == "INFERRED" and e["target_node_id"] == "contract" for e in graph["edges"])
    restricted = ok(api("GET", "/views/knowledge-graph", reviewer=True))
    assert restricted["coverage"] == "SEMANTIC_ONLY"
    file_id = "ast-" + canonical_hash([repo, "b" * 40, "src/export.py", "FILE", "src/export.py", None])
    node(api, file_id)
    ok(api("POST", f"/nodes/{file_id}/archive", {"expected_current_revision": 1, "reason": "Hidden history"}))
    visible = ok(api("GET", "/views/knowledge-graph"))
    assert all(entry["node_id"] != file_id for entry in visible["timeline"])


@pytest.mark.parametrize("change_criterion,verified_count", [(True, 0), (False, 1)])
def test_board_distinguishes_stale_evidence_and_refreshed_unverified_work(
    api, approved_review, change_criterion, verified_count
):
    stamp = approved_review["original_verification_stamp"]
    contract = ok(api("GET", "/nodes/contract"))["content"]
    changed = (
        {
            "acceptance_criteria": [
                c | {"description": "Revised requirement"} for c in contract["acceptance_criteria"]
            ]
        }
        if change_criterion
        else {"title": "Revision two"}
    )
    proposal = ok(
        api(
            "POST",
            "/proposals",
            {
                "target_node_id": "contract",
                "base_revision": 1,
                "proposed_content": contract | changed,
                "change_reason": "Updated contract",
            },
        ),
        201,
    )
    ok(
        api(
            "POST",
            f"/proposals/{proposal['proposal_id']}/decision",
            {"decision": "APPROVE", "expected_current_revision": 1},
        )
    )
    item = ok(api("GET", "/views/task-board"))["tasks"][0]
    assert (
        item["context_status"],
        item["verification_state"],
        item["review_decision"],
        item["approval_valid"],
        item["merge_eligible"],
    ) == ("STALE", "OBSOLETE", "APPROVED", False, False)
    pack_id = stamp["context_pack_id"]
    new = ok(api("POST", f"/context-packs/{pack_id}/refresh", {"session_id": "run-tests"}), 201)
    ok(
        api(
            "POST",
            "/context-packs/confirm-transition",
            {
                "task_node_id": "task",
                "session_id": "run-tests",
                "expected_pack_id": pack_id,
                "pack_id": new["pack_id"],
            },
        )
    )
    after = ok(api("GET", "/views/task-board"))["tasks"][0]
    assert (after["verified_criteria"], after["required_criteria"]) == (verified_count, 1)
    assert (
        after["context_status"],
        after["verification_state"],
        after["review_decision"],
        after["approval_valid"],
        after["merge_eligible"],
    ) == ("CURRENT", "UNVERIFIED", "APPROVED", False, False)
