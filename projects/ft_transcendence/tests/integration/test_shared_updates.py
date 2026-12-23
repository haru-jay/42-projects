from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
import psycopg

from . import test_knowledge
from .test_knowledge import decision, node, ok, suggest

# These cases use the fixture that can address both the source and destination pool.
api = test_knowledge.api


@pytest.fixture
def shared(api, client, pool_body, provisioning_headers, pool_id):
    source = ok(
        client.post(
            "/internal/v1/pools",
            headers=provisioning_headers | {"Idempotency-Key": str(uuid4())},
            json=pool_body | {"project_id": "shared-origin"},
        ),
        201,
    )["pool_id"]
    node(api, "Guide", "first", pool=source)
    request = {
        "source_kind": "ORG_SHARED",
        "source_reference": source + "/Guide",
        "source_revision": "1",
        "requested_node_prefix": "Copy-",
    }
    imported = ok(api("POST", "/imports", request), 202)
    ok(decision(api, imported["proposal_ids"][0], 0), 200)

    def revise_source(title):
        def source_api(method, path, body=None):
            return api(method, path, body, pool=source)

        observed = ok(source_api("GET", "/nodes/Guide"), 200)["revision"]
        prop = suggest(source_api, "Guide", title, revision=observed)
        ok(decision(source_api, prop["proposal_id"], observed), 200)

    return source, revise_source


def run(pool_id):
    from crewloom_core.db import shared_updates

    return shared_updates.run_once(pool_id=pool_id)


def test_source_change_proposes_once_and_keeps_locked_copy_history(api, pool_id, shared):
    _, revise_source = shared
    ok(api("POST", "/tasks", {"task_node_id": "task", "title": "task", "description": ""}), 201)
    ok(
        api(
            "PUT",
            "/tasks/task/requirements",
            {
                "expected_requirements_revision": 1,
                "binding_node_ids": ["Copy-Guide"],
                "state": "DRAFT",
                "reason": "snapshot",
            },
        ),
        200,
    )
    pack = ok(api("POST", "/context-packs/compile", {"task_node_id": "task", "session_id": "shared"}), 201)
    revise_source("upstream-v2")
    with ThreadPoolExecutor(max_workers=2) as workers:
        assert sum(workers.map(run, [pool_id, pool_id])) == 1
    assert not run(pool_id)
    proposals = ok(api("GET", "/proposals?status=PENDING"), 200)["items"]
    assert len(proposals) == 1 and proposals[0]["proposed_content"]["title"] == "upstream-v2"
    assert proposals[0]["base_revision"] == 1
    assert ok(api("GET", "/nodes/Copy-Guide"), 200)["content"]["title"] == "first"
    ok(decision(api, proposals[0]["proposal_id"], 1), 200)
    assert ok(api("GET", "/nodes/Copy-Guide"), 200)["shared_source"]["source_revision"] == 2
    assert ok(api("GET", "/nodes/Copy-Guide?revision=1"), 200)["shared_source"]["source_revision"] == 1
    assert (
        ok(api("GET", "/context-packs/" + pack["pack_id"]), 200)["locked_items"][0]["content"]["title"]
        == "first"
    )


@pytest.mark.parametrize("side", ["source", "destination"])
def test_original_delegation_revision_is_required_even_if_actor_reactivated(
    api,
    pool_id,
    shared,
    client,
    sync_headers,
    side,
):
    source, revise_source = shared
    revise_source("do-not-copy")
    changed = source if side == "source" else pool_id
    for rev, active in [(2, False), (3, True)]:
        ok(
            client.post(
                f"/internal/v1/pools/{changed}/actors/sync",
                headers=sync_headers(),
                json={
                    "membership_revision": rev,
                    "actor": {
                        "user_id": "member-1",
                        "display_name": "member",
                        "role": "OWNER",
                        "is_active": active,
                    },
                },
            ),
            200,
        )
    assert run(pool_id) and not run(pool_id)
    actor = {"revision": 3} if side == "destination" else None
    assert ok(api("GET", "/proposals?status=PENDING", actor=actor), 200)["items"] == []
    assert ok(api("GET", "/nodes/Copy-Guide", actor=actor), 200)["content"]["title"] == "first"


@pytest.mark.parametrize(("mode", "expected"), [("AUTO", "APPROVED"), ("NOTIFY_ONLY", "NOTIFIED")])
def test_updates_apply_destination_policy_and_skip_equivalent_content(api, pool_id, shared, mode, expected):
    _, revise_source = shared
    ok(api("PUT", "/policy", {"expected_revision": 1, "policy": {"ai_spec_proposal": mode}}), 200)
    revise_source("first")
    assert run(pool_id) and not run(pool_id)
    assert len(ok(api("GET", "/proposals"), 200)["items"]) == 1
    revise_source("changed")
    assert run(pool_id) and not run(pool_id)
    updates = [p for p in ok(api("GET", "/proposals"), 200)["items"] if p["operation"] == "UPDATE_NODE"]
    assert len(updates) == 1 and updates[0]["status"] == expected
    current = ok(api("GET", "/nodes/Copy-Guide"), 200)
    assert current["revision"] == (2 if mode == "AUTO" else 1)


def test_missing_local_dependency_retries_after_its_own_copy_is_approved(api, pool_id, shared, database_url):
    source, _ = shared
    node(api, "Contract", kind="CONTRACT", pool=source)
    prop = ok(
        api(
            "POST",
            "/proposals",
            {
                "target_node_id": "Guide",
                "base_revision": 1,
                "proposed_content": {
                    "title": "requires contract",
                    "content_markdown": "",
                    "relations": [{"relation_type": "REQUIRES_CONTRACT", "target_node_id": "Contract"}],
                },
                "change_reason": "new link",
            },
            pool=source,
        ),
        201,
    )
    ok(
        api(
            "POST",
            "/proposals/" + prop["proposal_id"] + "/decision",
            {"decision": "APPROVE", "expected_current_revision": 1},
            pool=source,
        ),
        200,
    )
    assert run(pool_id) and not run(pool_id)
    assert ok(api("GET", "/proposals?status=PENDING"), 200)["items"] == []
    dependent = ok(
        api(
            "POST",
            "/imports",
            {
                "source_kind": "ORG_SHARED",
                "source_reference": source + "/Contract",
                "source_revision": "1",
                "requested_node_prefix": "Copy-",
            },
        ),
        202,
    )
    ok(decision(api, dependent["proposal_ids"][0], 0), 200)
    with psycopg.connect(database_url) as db:
        assert (
            db.execute(
                """
            UPDATE core.shared_update_deliveries d SET available_at=clock_timestamp()
            FROM core.shared_update_subscriptions sub WHERE sub.grant_id=d.grant_id AND sub.destination_pool_id=%s
              AND d.state='PENDING' AND d.last_error='REAPPROVAL_REQUIRED'
        """,
                (pool_id,),
            ).rowcount
            == 1
        )
    assert run(pool_id) and not run(pool_id)
    proposals = ok(api("GET", "/proposals?status=PENDING"), 200)["items"]
    assert len(proposals) == 1 and proposals[0]["proposed_content"]["relations"] == [
        {"target_node_id": "Copy-Contract", "relation_type": "REQUIRES_CONTRACT"}
    ]


def test_initial_approval_catches_up_if_source_changed_before_subscription(api, pool_id, shared):
    source, _ = shared
    node(api, "Delayed", "original", pool=source)
    request = {
        "source_kind": "ORG_SHARED",
        "source_reference": source + "/Delayed",
        "source_revision": "1",
        "requested_node_prefix": "Copy-",
    }
    initial = ok(api("POST", "/imports", request), 202)

    def upstream(method, path, body=None):
        return api(method, path, body, pool=source)

    update = suggest(upstream, "Delayed", "published while waiting")
    ok(decision(upstream, update["proposal_id"], 1), 200)
    assert not run(pool_id)
    ok(decision(api, initial["proposal_ids"][0], 0), 200)
    assert run(pool_id)
    proposals = ok(api("GET", "/proposals?status=PENDING"), 200)["items"]
    assert len(proposals) == 1 and proposals[0]["proposed_content"]["title"] == "published while waiting"


def test_auto_policy_preserves_destination_edits_for_manual_reconciliation(api, pool_id, shared):
    _, revise_source = shared
    local = suggest(api, "Copy-Guide", "local revision")
    ok(decision(api, local["proposal_id"], 1), 200)
    ok(api("PUT", "/policy", {"expected_revision": 1, "policy": {"ai_spec_proposal": "AUTO"}}), 200)
    revise_source("upstream revision")
    assert run(pool_id)
    assert ok(api("GET", "/nodes/Copy-Guide"), 200)["content"]["title"] == "local revision"
    proposal, = ok(api("GET", "/proposals?status=PENDING"), 200)["items"]
    assert proposal["base_revision"] == 2 and proposal["proposed_content"]["title"] == "upstream revision"


def test_migration_recovers_legacy_copy_without_adopting_a_later_delegation(
    shared, pool_id, database_url, client, sync_headers
):
    from importlib.resources import files

    source, revise_source = shared
    revise_source("missed before migration")
    ok(
        client.post(
            f"/internal/v1/pools/{source}/actors/sync",
            headers=sync_headers(),
            json={
                "membership_revision": 7,
                "actor": {"user_id": "member-1", "display_name": "new delegation", "role": "OWNER"},
            },
        ),
        200,
    )
    script = files("crewloom_core.db").joinpath("migrations/019_shared_updates.sql").read_text(encoding="utf-8")
    with psycopg.connect(database_url) as db, db.transaction(force_rollback=True):
        db.execute("SET LOCAL search_path TO core, pg_catalog")
        db.execute("DROP TRIGGER share_approved_revision ON node_revisions")
        db.execute("DROP FUNCTION enqueue_shared_revision()")
        db.execute("DROP TABLE shared_update_deliveries,shared_update_subscriptions,shared_import_grants")
        db.execute(script)
        assert db.execute(
            """
            SELECT grant_.source_membership_revision,grant_.destination_membership_revision,
                   delivery.source_revision,delivery.state
            FROM shared_update_subscriptions sub JOIN shared_import_grants grant_ ON grant_.proposal_id=sub.grant_id
            JOIN shared_update_deliveries delivery USING(grant_id) WHERE sub.destination_pool_id=%s
            """,
            (pool_id,),
        ).fetchall() == [(1, 1, 2, "PENDING")]
