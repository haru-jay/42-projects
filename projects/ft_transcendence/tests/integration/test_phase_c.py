"""Cross-cutting Phase C cases through the delegated API."""

import psycopg
import pytest

from .phase_b import ok


def test_auto_policy_preserves_existing_acceptance_criteria(api):
    criterion = {"criterion_id": "c1", "description": "Every export is signed"}
    content = {"title": "Export", "content_markdown": "Signed export", "acceptance_criteria": [criterion]}
    ok(
        api(
            "POST",
            "/nodes",
            {"node_id": "export", "node_type": "REQ", "content": content, "change_reason": "initial"},
        ),
        201,
    )
    ok(api("PUT", "/policy", {"expected_revision": 1, "policy": {"ai_spec_proposal": "AUTO"}}))
    proposal = ok(
        api(
            "POST",
            "/proposals",
            {
                "target_node_id": "export",
                "base_revision": 1,
                "proposed_content": content | {"acceptance_criteria": []},
                "change_reason": "change gate",
            },
        ),
        201,
    )
    assert proposal["status"] == "PENDING"
    assert ok(api("GET", "/nodes/export"))["content"]["acceptance_criteria"] == [criterion]
    approved = ok(
        api(
            "POST",
            "/proposals/" + proposal["proposal_id"] + "/decision",
            {"decision": "APPROVE", "expected_current_revision": 1},
            reviewer=True,
        )
    )
    assert approved["resolved_by"] == "reviewer"


def test_operator_retry_is_admin_only_and_keeps_same_job_id(api, queue_for_retry):
    job_id = queue_for_retry
    path = f"/operator-jobs/{job_id}"
    failed = ok(api("GET", path))
    assert failed["state"] == "FAILED_RETRYABLE"
    assert api("POST", path + "/retry", {}, reviewer=True).status_code == 403
    retry = ok(api("POST", path + "/retry", {}, key="retry-derived"))
    assert retry["job_id"] == str(job_id) and retry["state"] == "QUEUED"
    assert ok(api("POST", path + "/retry", {}, key="retry-derived"))["job_id"] == str(job_id)


def test_compacted_retry_lookup_keeps_job_identity(
    api, queue_for_retry, client, actor_headers, pool_id, database_url
):
    path = f"/operator-jobs/{queue_for_retry}/retry"
    ok(api("POST", path, {}, key="compacted-job"))
    with psycopg.connect(database_url) as db:
        db.execute(
            "UPDATE core.idempotency_records SET response_body=NULL WHERE scope_key=%s AND idempotency_key=%s",
            (pool_id, "compacted-job"),
        )
    base = f"/internal/v1/pools/{pool_id}"
    record = ok(
        client.get(
            base + "/idempotency-records/compacted-job",
            headers=actor_headers(),
            params={"method": "POST", "canonical_path": base + path},
        )
    )
    assert record["result_resource_id"] == str(queue_for_retry)
    assert not record["full_response_available"]


def test_index_notification_requires_current_access_to_all_sources(api):
    from .test_rag import config, index

    for node, role in (("private", "OWNER"), ("visible", "GUEST")):
        ok(
            api(
                "POST",
                "/nodes",
                {
                    "node_id": node,
                    "node_type": "REQ",
                    "min_role": role,
                    "change_reason": "new",
                    "content": {"title": node, "content_markdown": node},
                },
            ),
            201,
        )
    ok(config(api))
    ok(
        api(
            "PUT", "/policy", {"expected_revision": 1, "policy": {"index_and_diagram_refresh": "NOTIFY_ONLY"}}
        )
    )
    cursors = [ok(api("GET", "/events/visible", reviewer=value))["next_cursor"] for value in (False, True)]
    response = index(api, "private", "visible")
    assert response["state"] == "NOTIFIED"

    def subjects(cursor, reviewer):
        events = ok(api("GET", "/events/visible?cursor=" + cursor, reviewer=reviewer))["events"]
        return [(e["topic"], e["subject_id"]) for e in events]

    notice = ("KNOWLEDGE", response["job_id"])
    assert notice in subjects(cursors[0], False)
    assert notice not in subjects(cursors[1], True)


def test_search_storage_matches_installed_postgres_extensions(database_url):
    with psycopg.connect(database_url) as db:
        vector, trigram = db.execute("""SELECT to_regtype('public.vector') IS NOT NULL,
            to_regprocedure('public.word_similarity(text,text)') IS NOT NULL""").fetchone()
        (storage,) = db.execute("""SELECT format_type(atttypid,atttypmod) FROM pg_attribute
            WHERE attrelid='core.node_search_documents'::regclass AND attname='embedding'""").fetchone()
        indexes = {
            name
            for (name,) in db.execute("""SELECT indexname FROM pg_indexes
            WHERE schemaname='core' AND tablename='node_search_documents'""")
        }
    assert storage == ("vector(1536)" if vector else "real[]")
    assert ("search_vector" in indexes) == vector
    assert ("search_trigram" in indexes) == trigram


def test_rag_discards_answer_if_access_changes_during_generation(api, monkeypatch, database_url, pool_id):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from .test_rag import config
    from crewloom_core.worker import models

    ok(
        api(
            "POST",
            "/nodes",
            {
                "node_id": "brief",
                "node_type": "REQ",
                "change_reason": "new",
                "content": {"title": "brief", "content_markdown": "export policy"},
            },
        ),
        201,
    )
    ok(config(api))
    waiting, release = Event(), Event()

    def generate(*args, **kwargs):
        waiting.set()
        assert release.wait(10)
        return {"answer": "private [S1]", "citations": ["S1"], "status": "GROUNDED"}, {
            "input_tokens": 2,
            "output_tokens": 3,
        }

    monkeypatch.setattr(models, "generate", generate)
    with ThreadPoolExecutor(max_workers=1) as executor:
        work = executor.submit(api, "POST", "/rag/query", {"question": "export"}, reviewer=True)
        try:
            assert waiting.wait(10)
            with psycopg.connect(database_url) as db:
                db.execute(
                    "SELECT 1 FROM core.knowledge_pools WHERE pool_id=%s FOR UPDATE NOWAIT", (pool_id,)
                )
            ok(api("PATCH", "/nodes/brief/access", {"expected_min_role": "GUEST", "min_role": "OWNER"}))
        finally:
            release.set()
        response = work.result(timeout=10)
    assert response.status_code == 409 and "private" not in response.text


@pytest.fixture
def queue_for_retry(database_url, pool_id, monkeypatch):
    from crewloom_core.worker import jobs

    monkeypatch.setattr(jobs, "_dispatch", lambda kind: (lambda ctx, job: None, None))
    with psycopg.connect(database_url) as db:
        return db.execute(
            """
            INSERT INTO core.derived_jobs(pool_id,kind,input_fingerprint,payload,state,error,
                                          requested_by,membership_revision,attempts)
            VALUES (%s,'INDEX','retry','{}','FAILED','PROCESSING_FAILED','member-1',1,1) RETURNING job_id
        """,
            (pool_id,),
        ).fetchone()[0]
