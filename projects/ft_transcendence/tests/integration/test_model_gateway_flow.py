"""Exercise the worker and query against a local gateway speaking the JSON wire protocol."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from crewloom_core.worker import jobs, models
from .phase_b import ok
from .test_rag import config, index, query
from .test_packs import node


@pytest.fixture
def gateway(monkeypatch):
    class Gateway(BaseHTTPRequestHandler):
        calls = []
        dimensions = 1536

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.calls.append((self.path, self.headers.get("Authorization"), payload))
            if self.path == "/v1/embeddings":
                response = {
                    "data": [
                        {"index": i, "embedding": [1.0] + [0.0] * (self.dimensions - 1)}
                        for i in range(len(payload["input"]))
                    ]
                }
            else:
                prompt = json.loads(payload["messages"][-1]["content"])
                ref = prompt["evidence"][0]["citation_id"]
                result = {"status": "GROUNDED", "answer": f"Export [{ref}]", "citations": [ref]}
                response = {
                    "choices": [{"message": {"content": json.dumps(result)}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 4},
                }
            body = json.dumps(response).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    monkeypatch.setenv("CORE_LLM_BASE_URL", "https://gateway.invalid/v1")
    monkeypatch.setenv("CORE_LLM_CREDENTIAL_REFERENCE", "vault/rag")
    monkeypatch.setenv("CORE_LLM_API_KEY", "local-fixture")
    with ThreadingHTTPServer(("127.0.0.1", 0), Gateway) as server:
        host, port = server.server_address
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        transport = models._transport

        def loopback(url, body, key):
            # Replace only the test connection's address. Production JSON encoding, headers and decoding run.
            return transport(url.replace("https://gateway.invalid", f"http://{host}:{port}"), body, key)

        monkeypatch.setattr(models, "_transport", loopback)
        try:
            yield Gateway
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize(
    "model,options",
    [
        ("text-embedding-3-small", {}),
        ("proxy/encoder", {"send_embedding_dimensions": False}),
        ("proxy/encoder", {"send_embedding_dimensions": True}),
    ],
)
def test_index_to_query_over_gateway_wire(api, pool_id, gateway, model, options):
    node(api, "export", content_markdown="export flow\npassword=source-secret-value")
    view = ok(config(api, generation_model="proxy/writer", embedding_model=model, **options))
    enabled = options.get("send_embedding_dimensions", False)
    assert view["send_embedding_dimensions"] is enabled
    assert ok(api("GET", "/rag/configuration")) == view
    job = index(api, "export")
    assert jobs.run_once(pool_id=pool_id)
    assert ok(api("GET", "/index-jobs/" + job["job_id"]))["state"] == "SUCCEEDED"
    answer = query(api, "export")
    assert answer["status"] == "GROUNDED" and answer["sources"][0]["node_id"] == "export"
    assert not answer["index_lagging"] and answer["usage"]["input_tokens"] == 10
    assert answer["usage"]["provider_model"] == "proxy/writer"
    calls = gateway.calls
    assert [call[0] for call in calls] == ["/v1/embeddings", "/v1/embeddings", "/v1/chat/completions"]
    assert all(key == "Bearer local-fixture" for _, key, _ in calls)
    assert "source-secret-value" not in json.dumps(calls)
    extra = {"dimensions": 1536} if enabled else {}
    assert calls[0][2] == {"model": model, "input": ["export\nexport flow\npassword=[REDACTED]"], **extra}
    assert calls[1][2] == {"model": model, "input": ["export"], **extra}
    assert calls[2][2]["model"] == "proxy/writer" and "dimensions" not in calls[2][2]


@pytest.mark.parametrize("send", [False, True])
def test_actual_embedding_length_checked_before_storage_and_search(api, pool_id, gateway, send):
    node(api, "guide", content_markdown="mars")
    ok(config(api, send_embedding_dimensions=send))
    job = index(api)
    gateway.dimensions = 3072
    assert jobs.run_once(pool_id=pool_id)
    failed = ok(api("GET", "/index-jobs/" + job["job_id"]))
    assert (failed["state"], failed["error"]) == ("FAILED", "CAPABILITY_UNAVAILABLE")
    assert ok(api("GET", "/rag/index-status"))["missing_nodes"] == 1
    gateway.dimensions = 1536
    ok(api("POST", "/operator-jobs/" + job["job_id"] + "/retry"))
    assert jobs.run_once(pool_id=pool_id)
    assert query(api, "planet")["status"] == "GROUNDED"
    gateway.dimensions = 1535
    assert query(api, "planet")["sources"] == []
    assert query(api, "mars")["sources"][0]["node_id"] == "guide"


def test_revocation_after_embedding_stops_generation_and_result(api, pool_id, gateway, monkeypatch, sync_headers):
    node(api, "handoff", content_markdown="export procedure")
    ok(config(api))
    index(api, "handoff")
    assert jobs.run_once(pool_id=pool_id)
    gateway.calls.clear()
    original = models._transport

    def revoke_after_embedding(url, body, key):
        reply = original(url, body, key)
        if url.endswith("/embeddings"):
            ok(api("POST", "/actors/sync", {
                "membership_revision": 2,
                "actor": {"user_id": "reviewer", "display_name": "R", "role": "REVIEWER", "is_active": False},
            }, headers=sync_headers()))
        return reply

    monkeypatch.setattr(models, "_transport", revoke_after_embedding)
    response = api("POST", "/rag/query", {"question": "export procedure"}, reviewer=True)
    assert response.status_code == 409 and response.json()["error_code"] == "REVISION_CONFLICT"
    assert "export procedure" not in response.text
    assert [call[0] for call in gateway.calls] == ["/v1/embeddings"]
