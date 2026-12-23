"""PostgreSQL retrieval, immutable index inputs and provider-boundary tests."""

import json

import psycopg
from psycopg.types.json import Jsonb
import pytest

from .phase_b import ok
from .test_packs import issue, node, requirements, revise, task


def config(api, revision=0, **updates):
    return api(
        "PUT",
        "/rag/configuration",
        {
            "expected_revision": revision,
            "generation_model": "writer",
            "embedding_model": "encoder",
            "embedding_dimensions": 1536,
            "prompt_version": "rag-v1",
            "max_context_tokens": 8192,
            "max_graph_nodes": 10,
            "credential_reference": "vault/rag",
            **updates,
        },
    )


def query(api, question, **fields):
    return ok(api("POST", "/rag/query", {"question": question, **fields}))


def index(api, *nodes, **options):
    return ok(api("POST", "/index-jobs", {"node_ids": nodes, "reason": "refresh"}, **options), 202)


@pytest.fixture
def provider(monkeypatch):
    from crewloom_core.worker import models

    prompts, embeddings = [], []

    def embed(ctx, model, texts, credential_reference=None, *, dimensions=None):
        assert credential_reference == "vault/rag"
        embeddings.extend(texts)
        return [
            ([0.0, 1.0] if "mars" in t.lower() or "planet" in t.lower() else [1.0, 0.0]) + [0.0] * 1534
            for t in texts
        ]

    def generate(ctx, model, prompt, *, credential_reference=None):
        assert model == "writer" and credential_reference == "vault/rag"
        doc = json.loads(prompt)
        prompts.append(doc)
        refs = [item["citation_id"] for item in doc["evidence"]]
        return (
            {"answer": " ".join(f"[{ref}]" for ref in refs), "citations": refs, "status": "GROUNDED"},
            {"input_tokens": 12, "output_tokens": 6},
        )

    monkeypatch.setattr(models, "embed", embed)
    monkeypatch.setattr(models, "generate", generate)
    return prompts, embeddings


def test_configuration_cas_dimension_and_opaque_credential(api):
    assert api("GET", "/rag/configuration").status_code == 404
    assert config(api, embedding_dimensions=3).status_code == 422
    for invalid in ("false", 1, None):
        assert config(api, send_embedding_dimensions=invalid).status_code == 422
    assert config(api, credential_reference="Bearer unsafe").status_code == 422
    view = ok(config(api))
    assert view["send_embedding_dimensions"] is False
    assert view["revision"] == 1 and "credential_reference" not in view
    assert api("GET", "/rag/configuration").json() == view
    assert config(api).status_code == 409
    assert ok(config(api, 1, generation_model="writer-next"))["revision"] == 2


def test_legacy_configuration_and_dimension_mode_change(api, pool_id, database_url, provider):
    from crewloom_core.contracts.shared_schemas import canonical_hash
    from crewloom_core.worker import jobs

    legacy = {
        "generation_model": "writer", "embedding_model": "encoder", "embedding_dimensions": 1536,
        "prompt_version": "rag-v1", "max_context_tokens": 8192, "max_graph_nodes": 10,
    }
    payload = dict(legacy, expected_revision=0, credential_reference="vault/rag")
    with psycopg.connect(database_url) as db:
        db.execute(
            """INSERT INTO core.rag_configuration_revisions
               (pool_id,revision,public_configuration,credential_reference,created_by)
               VALUES (%s,1,%s,'vault/rag','member-1')""",
            (pool_id, Jsonb(legacy)),
        )
        db.execute(
            """INSERT INTO core.idempotency_records
               (scope_key,principal,method,canonical_path,idempotency_key,request_hash,response_status,
                response_body,status,completed_at,full_response_expires_at,minimal_record_expires_at)
               VALUES (%s,'service-api:member-1','PUT',%s,'old-key',%s,200,%s,'COMPLETED',
                       now(),now()+interval '720 hours',now()+interval '2160 hours')""",
            (pool_id, f"/internal/v1/pools/{pool_id}/rag/configuration", canonical_hash(payload),
             Jsonb(dict(legacy, revision=1))),
        )
    view = dict(legacy, revision=1, send_embedding_dimensions=False)
    assert ok(api("GET", "/rag/configuration")) == view
    assert ok(api("PUT", "/rag/configuration", payload, key="old-key")) == view
    payload["send_embedding_dimensions"] = False
    assert ok(api("PUT", "/rag/configuration", payload, key="old-key")) == view
    payload["send_embedding_dimensions"] = True
    assert api("PUT", "/rag/configuration", payload, key="old-key").json()["error_code"] == "IDEMPOTENCY_CONFLICT"
    node(api, "guide", content_markdown="mars")
    revise(api, "guide", content_markdown="forest")
    assert jobs.run_once(pool_id=pool_id) and jobs.run_once(pool_id=pool_id)
    assert query(api, "planet", mode="HISTORY")["sources"][0]["revision_number"] == 1
    old = index(api)
    ok(config(api, 1, send_embedding_dimensions=True))
    assert ok(api("GET", "/rag/index-status"))["stale_nodes"] == 1
    assert query(api, "planet", mode="HISTORY")["sources"] == []
    assert query(api, "forest")["index_lagging"]
    assert jobs.run_once(pool_id=pool_id)
    assert ok(api("GET", "/index-jobs/" + old["job_id"]))["error"] == "REAPPROVAL_REQUIRED"
    assert jobs.run_once(pool_id=pool_id)
    assert not query(api, "planet", mode="HISTORY")["index_lagging"]
    assert ok(api("GET", "/rag/index-status"))["indexed_nodes"] == 1
    ok(config(api, 2, generation_model="next-writer", send_embedding_dimensions=True))
    assert not jobs.run_once(pool_id=pool_id)


def test_sparse_fallback_finds_a_keyword_in_a_natural_language_question(api, provider):
    ok(config(api))
    node(api, "monitor", content_markdown="Observability")
    answer = query(api, "Which component handles observability?")
    assert [(item["node_id"], item["revision_number"]) for item in answer["sources"]] == [("monitor", 1)]


def test_current_sparse_fallback_expands_only_authorized_two_hops(api, provider):
    ok(config(api))
    node(api, "four")
    node(api, "three", relations=[{"relation_type": "TARGETS", "target_node_id": "four"}])
    node(api, "two", relations=[{"relation_type": "TARGETS", "target_node_id": "three"}])
    ok(
        api(
            "POST",
            "/nodes",
            {
                "node_id": "private",
                "node_type": "REQ",
                "min_role": "OWNER",
                "change_reason": "private",
                "content": {"title": "private", "content_markdown": "opaque"},
            },
        ),
        201,
    )
    node(
        api,
        "one",
        content_markdown="saffron\npassword: credential-fixture",
        relations=[{"relation_type": "TARGETS", "target_node_id": key} for key in ["two", "private"]],
    )
    node(api, "unsafe", content_markdown="saffron\n-----BEGIN PRIVATE KEY-----")
    answer = ok(api("POST", "/rag/query", {"question": "saffron"}, reviewer=True))
    assert answer["status"] == "GROUNDED" and answer["index_lagging"]
    assert {(s["node_id"], s["revision_number"]) for s in answer["sources"]} == {
        ("one", 1),
        ("two", 1),
        ("three", 1),
    }
    assert {(e["source_node_id"], e["target_node_id"]) for e in answer["mini_graph"]["edges"]} == {
        ("one", "two"),
        ("two", "three"),
    }
    prompt = json.dumps(provider[0][-1])
    assert "credential-fixture" not in prompt and "[REDACTED]" in prompt and "private" not in prompt
    assert answer["usage"]["input_tokens"] == 12
    assert query(api, "unmatchedword")["status"] == "NO_EVIDENCE"


def test_history_and_pack_use_evidence_from_requested_revision(api, provider):
    ok(config(api))
    task(api)
    node(api, "binding", content_markdown="oldword")
    requirements(api, ["binding"])
    pack = issue(api)
    revise(api, "binding", content_markdown="newword")
    assert query(api, "oldword")["status"] == "NO_EVIDENCE"
    assert query(api, "oldword", mode="HISTORY")["sources"][0]["revision_number"] == 1
    assert query(api, "oldword", context_pack_id=pack["pack_id"])["sources"][0]["revision_number"] == 1
    assert query(api, "newword", context_pack_id=pack["pack_id"])["sources"] == []
    assert (
        api(
            "POST", "/rag/query", {"question": "oldword", "context_pack_id": pack["pack_id"]}, reviewer=True
        ).status_code
        == 404
    )


def test_invalid_model_citations_conflict_and_prompt_budget(api, provider, monkeypatch):
    from crewloom_core.worker import models

    ok(config(api))
    node(api, "known", content_markdown="mint")
    node(api, "known2", content_markdown="mint")

    def respond(output):
        monkeypatch.setattr(
            models, "generate", lambda *a, **kw: (output, {"input_tokens": 1, "output_tokens": 2})
        )

    for output in (
        {"answer": "fabrication [S99]", "citations": ["S99"], "status": "GROUNDED"},
        {"answer": "fabrication [S99]", "citations": ["S1"], "status": "GROUNDED"},
        {"answer": "conflict [S1]", "citations": ["S1"], "status": "CONFLICTING_SOURCES"},
    ):
        respond(output)
        answer = query(api, "mint")
        assert (
            answer["status"] == "NO_EVIDENCE"
            and answer["sources"] == []
            and "fabrication" not in answer["answer"]
        )
    respond({"answer": "conflict [S1] [S2]", "citations": ["S1", "S2"], "status": "CONFLICTING_SOURCES"})
    assert query(api, "mint")["status"] == "CONFLICTING_SOURCES"
    ok(config(api, 1, max_context_tokens=1))
    assert query(api, "mint")["status"] == "NO_EVIDENCE"


def test_index_policy_dense_model_isolation_and_current_fallback(api, provider, database_url, pool_id):
    from crewloom_core.worker import jobs

    node(api, "red", content_markdown="mars\npassword: credential-fixture")
    node(api, "green", content_markdown="forest")
    ok(config(api))
    policy = lambda rev, mode: ok(
        api("PUT", "/policy", {"expected_revision": rev, "policy": {"index_and_diagram_refresh": mode}})
    )
    policy(1, "NOTIFY_ONLY")
    assert index(api, "red")["state"] == "NOTIFIED"
    policy(2, "APPROVAL_REQUIRED")
    queued = index(api)
    assert queued["state"] == "WAITING_APPROVAL" and queued["pending_nodes"] == 2
    assert not jobs.run_once(pool_id=pool_id)
    path = "/index-jobs/" + queued["job_id"]
    assert ok(api("POST", path + "/decision", {"decision": "APPROVE"}, reviewer=True))["state"] == "QUEUED"
    assert jobs.run_once(pool_id=pool_id)
    assert ok(api("GET", path))["state"] == "SUCCEEDED"
    assert len(ok(api("GET", "/index-jobs?status=SUCCEEDED"))["items"]) == 1
    assert all("credential-fixture" not in text for text in provider[1])
    answer = query(api, "planet")
    assert not answer["index_lagging"] and [s["node_id"] for s in answer["sources"]] == ["red"]
    with psycopg.connect(database_url) as db:
        assert db.execute(
            "SELECT count(*) FROM core.node_search_documents WHERE pool_id=%s", (pool_id,)
        ).fetchone() == (2,)
    ok(config(api, 1, embedding_model="other"))
    answer = query(api, "planet")
    assert answer["index_lagging"] and answer["sources"] == []
    policy(3, "AUTO")
    pending = index(api, "red")
    revise(api, "red", content_markdown="vermillion")
    assert jobs.run_once(pool_id=pool_id)
    assert ok(api("GET", "/index-jobs/" + pending["job_id"]))["state"] == "FAILED"
    result = query(api, "vermillion")
    assert result["index_lagging"] and result["sources"][0]["revision_number"] == 2


def test_approved_revisions_queue_with_live_policy_and_fingerprint(api):
    ok(config(api))
    for revision, mode, state in [
        (1, "NOTIFY_ONLY", "NOTIFIED"),
        (2, "APPROVAL_REQUIRED", "WAITING_APPROVAL"),
        (3, "AUTO", "QUEUED"),
    ]:
        ok(
            api(
                "PUT",
                "/policy",
                {"expected_revision": revision, "policy": {"index_and_diagram_refresh": mode}},
            )
        )
        node(api, "item-" + str(revision))
        results = ok(api("GET", "/index-jobs?status=" + state))["items"]
        assert len(results) == 1 and results[0]["pending_nodes"] == 1


def test_approved_jobs_keep_old_vectors_for_pack_and_history(api, provider, pool_id):
    from crewloom_core.worker import jobs

    task(api)
    ok(config(api))
    node(api, "binding", content_markdown="mars")
    requirements(api, ["binding"])
    pack = issue(api)
    revise(api, "binding", content_markdown="forest")
    assert jobs.run_once(pool_id=pool_id) and jobs.run_once(pool_id=pool_id)
    states = [item["state"] for item in ok(api("GET", "/index-jobs"))["items"]]
    assert states == ["SUCCEEDED", "SUCCEEDED"]
    assert query(api, "planet")["sources"] == []
    history = query(api, "planet", mode="HISTORY")["sources"]
    assert [(item["node_id"], item["revision_number"]) for item in history] == [("binding", 1)]
    anchored = query(api, "planet", context_pack_id=pack["pack_id"])
    assert not anchored["index_lagging"] and anchored["sources"][0]["revision_number"] == 1


def test_manual_reindex_backfills_approved_history_before_model_configuration(api, provider, pool_id):
    from crewloom_core.worker import jobs

    node(api, "guide", content_markdown="mars")
    revise(api, "guide", content_markdown="forest")
    ok(config(api))
    scheduled = index(api, "guide")
    assert jobs.run_once(pool_id=pool_id)
    assert ok(api("GET", "/index-jobs/" + scheduled["job_id"]))["state"] == "SUCCEEDED"
    historical = query(api, "planet", mode="HISTORY")
    assert [(item["node_id"], item["revision_number"]) for item in historical["sources"]] == [("guide", 1)]
    assert not historical["index_lagging"] and query(api, "planet")["sources"] == []


def test_query_expands_into_caller_authorized_snapshot_with_commit_provenance(
    api, suite_definition, provider, monkeypatch, pool_id
):
    from .test_analysis import finding, run, snapshot, stub

    body = snapshot(api, suite_definition["repository_id"])
    ok(config(api))
    with monkeypatch.context() as drift:
        stub(drift, finding("src/export.py:2", "MATCH"))
        job = ok(api("POST", "/drift-analyses", body), 202)
        run(pool_id)
        assert ok(api("GET", "/drift-analyses/" + job["analysis_id"]))["state"] == "READY"
    answer = query(api, "Export")
    graph = answer["mini_graph"]
    assert graph["source_commit_sha"] == "b" * 40 and graph["coverage"] == "CHANGED_FILES"
    assert {"INFERRED", "EXTRACTED"} <= {edge["provenance"] for edge in graph["edges"]}
    assert "src/export.py" in json.dumps(provider[0][-1]) and "secret.py" not in json.dumps(provider[0][-1])
    other = ok(api("POST", "/rag/query", {"question": "Export"}, reviewer=True))
    assert other["mini_graph"]["source_commit_sha"] is None
    assert "src/export.py" not in json.dumps(provider[0][-1])


def test_reciprocal_ranks_promote_combined_candidate_within_one_node_budget(
    api, provider, pool_id, monkeypatch
):
    from crewloom_core.worker import jobs, models

    for key, text in [
        ("lexical", "reservoir reservoir reservoir"),
        ("combined", "reservoir"),
        ("dense", "aquifer"),
        ("approximate", "observability"),
    ]:
        node(api, key, content_markdown=text)
    ok(config(api, max_graph_nodes=1))

    def embed(ctx, model, texts, credential_reference=None, *, dimensions=None):
        def pair(text):
            if text == "reservoir" or text.startswith("dense"):
                return [1, 0]
            if text.startswith("combined"):
                return [0.8, 0.6]
            return [0, 1]

        return [pair(text) + [0] * 1534 for text in texts]

    monkeypatch.setattr(models, "embed", embed)
    index(api)
    assert jobs.run_once(pool_id=pool_id)
    result = query(api, "reservoir")
    assert [source["node_id"] for source in result["sources"]] == ["combined"]
    assert result["mini_graph"]["truncated"]

    def unavailable(*args, **kwargs):
        raise models.unavailable()

    monkeypatch.setattr(models, "embed", unavailable)
    assert query(api, "observabilty")["sources"][0]["node_id"] == "approximate"


def test_index_retry_rechecks_current_visibility_before_model_egress(api, provider, pool_id):
    from crewloom_core.worker import jobs

    node(api, "scope", content_markdown="restricted fixture")
    ok(config(api))
    job = index(api, "scope", reviewer=True)

    def set_role(old, new):
        ok(api("PATCH", "/nodes/scope/access", {"expected_min_role": old, "min_role": new}))

    set_role("GUEST", "OWNER")
    assert jobs.run_once(pool_id=pool_id)
    assert provider[1] == []
    path = "/index-jobs/" + job["job_id"]
    assert ok(api("GET", path))["state"] == "FAILED"
    assert api("GET", path, reviewer=True).status_code == 404
    assert ok(api("GET", "/index-jobs", reviewer=True))["items"] == []
    set_role("OWNER", "GUEST")
    ok(api("POST", "/operator-jobs/" + job["job_id"] + "/retry"))
    assert jobs.run_once(pool_id=pool_id)
    assert ok(api("GET", path, reviewer=True))["state"] == "SUCCEEDED"
