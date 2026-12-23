"""Exercise index operations through the delegated API and a real PostgreSQL worker."""

from uuid import uuid4

import psycopg

from .phase_b import ok
from .test_packs import node, revise
from .test_rag import config, index, provider, query

from crewloom_core import redactor
from crewloom_core.worker import jobs


def coverage(api, **options):
    return ok(api("GET", "/rag/index-status", **options))


def counts(view):
    return view["indexed_nodes"], view["stale_nodes"], view["missing_nodes"]


def test_coverage_reports_only_live_readable_heads(
    api, pool_id, client, pool_body, provisioning_headers, actor_headers, provider
):
    node(api, "old", content_markdown="oldword")
    ok(config(api))
    index(api, "old")
    assert jobs.run_once(pool_id=pool_id)
    revise(api, "old", content_markdown="newword")
    node(api, "fresh")
    ok(api("PATCH", "/nodes/fresh/access", {"expected_min_role": "GUEST", "min_role": "OWNER"}))
    node(api, "archived")
    ok(api("POST", "/nodes/archived/archive", {"expected_current_revision": 1, "reason": "retired"}))

    view = coverage(api)
    assert counts(view) == (0, 1, 1)
    assert view["index_lagging"] and view["oldest_unindexed_revision_at"]
    assert counts(coverage(api, reviewer=True)) == (0, 1, 0)
    second = ok(
        client.post(
            "/internal/v1/pools",
            headers=provisioning_headers | {"Idempotency-Key": str(uuid4())},
            json=pool_body | {"project_id": "other"},
        ),
        201,
    )["pool_id"]

    def other(method, path, body=None):
        return client.request(
            method, f"/internal/v1/pools/{second}{path}", headers=actor_headers(), json=body
        )

    ok(config(other))
    assert counts(coverage(other)) == (0, 0, 0)
    assert not coverage(other)["index_lagging"]
    assert jobs.run_once(pool_id=pool_id)
    assert counts(coverage(api, reviewer=True)) == (1, 0, 0)
    assert coverage(api, reviewer=True)["oldest_unindexed_revision_at"] is None


def test_model_change_schedules_policy_governed_rebuild_and_preserves_sparse_answers(api, provider, pool_id):
    node(api, "guide", content_markdown="mars\npassword=fixture-value")
    ok(config(api))
    index(api)
    assert jobs.run_once(pool_id=pool_id)
    ok(
        api(
            "PUT",
            "/policy",
            {"expected_revision": 1, "policy": {"index_and_diagram_refresh": "APPROVAL_REQUIRED"}},
        )
    )
    ok(config(api, 1, embedding_model="encoder-v2"))
    pending = ok(api("GET", "/index-jobs?status=WAITING_APPROVAL"))["items"]
    assert len(pending) == 1 and pending[0]["model_config_revision"] == 2
    assert not jobs.run_once(pool_id=pool_id)
    assert query(api, "planet")["sources"] == []
    answer = query(api, "mars")
    assert answer["index_lagging"] and answer["sources"][0]["node_id"] == "guide"
    ok(api("POST", "/index-jobs/" + pending[0]["job_id"] + "/decision", {"decision": "APPROVE"}))
    assert jobs.run_once(pool_id=pool_id)
    view = coverage(api)
    assert counts(view) == (1, 0, 0) and not view["index_lagging"]
    assert (view["embedding_model"], view["embedding_dimensions"], view["model_config_revision"]) == (
        "encoder-v2",
        1536,
        2,
    )
    assert query(api, "planet")["sources"][0]["node_id"] == "guide"
    assert all("fixture-value" not in text for text in provider[1])
    ok(config(api, 2, embedding_model="encoder-v2", prompt_version="prompt-v2"))
    assert ok(api("GET", "/index-jobs?status=WAITING_APPROVAL"))["items"] == []


def test_completed_job_can_repair_a_lost_projection_multiple_times(api, database_url, pool_id, provider):
    node(api, "guide", content_markdown="mars")
    ok(config(api))
    previous = index(api, "guide", key="first")
    original_id = previous["job_id"]
    assert jobs.run_once(pool_id=pool_id)
    for attempt in range(2):
        with psycopg.connect(database_url) as db:
            db.execute("DELETE FROM core.node_search_documents WHERE pool_id=%s", (pool_id,))
        repair = index(api, "guide", key=f"repair-{attempt}")
        assert repair["state"] == "QUEUED" and repair["job_id"] != previous["job_id"]
        assert index(api, "guide")["job_id"] == repair["job_id"]
        assert index(api, "guide", key="first")["job_id"] == original_id
        assert jobs.run_once(pool_id=pool_id)
        assert not query(api, "planet")["index_lagging"]
        previous = repair


def test_queued_rebuild_remains_valid_after_a_prompt_change(api, pool_id, provider):
    node(api, "guide", content_markdown="mars")
    ok(config(api))
    queued = index(api)
    ok(config(api, 1, prompt_version="prompt-v2"))
    assert jobs.run_once(pool_id=pool_id)
    assert ok(api("GET", "/index-jobs/" + queued["job_id"]))["state"] == "SUCCEEDED"
    assert not query(api, "planet")["index_lagging"]


def test_quarantined_history_does_not_schedule_a_repair_after_success(api, pool_id, provider):
    node(api, "guide", content_markdown="-----BEGIN PRIVATE KEY-----")
    revise(api, "guide", content_markdown="forest")
    ok(config(api))
    original = index(api, "guide")
    assert jobs.run_once(pool_id=pool_id)
    assert not query(api, "forest")["index_lagging"]
    repeat = index(api, "guide")
    assert (repeat["job_id"], repeat["state"]) == (original["job_id"], "SUCCEEDED")


def test_dimension_mismatch_rolls_back_the_entire_rebuild(api, pool_id, provider, monkeypatch):
    from crewloom_core.worker import models

    for key in ["a", "b"]:
        node(api, key, content_markdown="source-" + key)
    ok(config(api))
    job = index(api)
    original = models.embed
    with monkeypatch.context() as invalid:

        def embed(ctx, model, texts, reference, *, dimensions=None):
            if "source-b" in texts[0]:
                return [[1.0]]
            return original(ctx, model, texts, reference, dimensions=dimensions)

        invalid.setattr(models, "embed", embed)
        assert jobs.run_once(pool_id=pool_id)
    view = ok(api("GET", "/index-jobs/" + job["job_id"]))
    assert (view["state"], view["failed_nodes"], view["error"]) == ("FAILED", 2, "CAPABILITY_UNAVAILABLE")
    assert counts(coverage(api)) == (0, 0, 2)
    assert query(api, "source-a")["index_lagging"]
    ok(api("POST", "/operator-jobs/" + job["job_id"] + "/retry"))
    assert jobs.run_once(pool_id=pool_id)
    assert counts(coverage(api)) == (2, 0, 0)


def test_outdated_redaction_is_excluded_and_rebuilt_for_history_and_current(
    api, database_url, pool_id, provider, monkeypatch
):
    node(api, "guide", content_markdown="mars\npassword=fixture-value")
    revise(api, "guide", content_markdown="forest")
    ok(config(api))
    original = index(api, "guide")
    assert jobs.run_once(pool_id=pool_id)
    with psycopg.connect(database_url) as db:
        db.execute(
            """
            UPDATE core.node_search_documents d SET search_text='staleonly',
                redaction_rule_version=CASE WHEN r.revision_number>1 THEN d.redaction_rule_version END
            FROM core.node_revisions r WHERE (d.pool_id,d.revision_id)=(r.pool_id,r.revision_id) AND d.pool_id=%s
        """,
            (pool_id,),
        )
    monkeypatch.setattr(redactor, "RULE_VERSION", "next-rules")
    assert query(api, "staleonly", mode="HISTORY")["sources"] == []
    assert query(api, "planet", mode="HISTORY")["sources"] == []
    fallback = query(api, "mars", mode="HISTORY")
    assert fallback["index_lagging"] and fallback["sources"][0]["revision_number"] == 1
    assert counts(coverage(api)) == (0, 1, 0)
    repair = index(api, "guide")
    assert repair["job_id"] != original["job_id"] and jobs.run_once(pool_id=pool_id)
    assert query(api, "planet", mode="HISTORY")["sources"][0]["revision_number"] == 1
    with psycopg.connect(database_url) as db:
        docs = db.execute(
            "SELECT redaction_rule_version,search_text FROM core.node_search_documents "
            "WHERE pool_id=%s ORDER BY search_text",
            (pool_id,),
        ).fetchall()
    assert docs == [
        (redactor.RULE_VERSION, "guide\nforest"),
        (redactor.RULE_VERSION, "guide\nmars\npassword=[REDACTED]"),
    ]
