from types import SimpleNamespace

import pytest
from starlette.requests import Request

from crewloom_core.api.access import DomainError
from crewloom_core.config import Settings
from crewloom_core.worker import models


def context(**settings):
    return SimpleNamespace(
        request=Request({"type": "http"}),
        settings=Settings(llm_api_key="fixture", llm_base_url="https://gateway.invalid", **settings),
    )


def test_model_boundary_scrubs_cookie_material_in_both_directions(monkeypatch):
    sent = []

    def reply(_url, body, _key):
        sent.append(body)
        return {
            "choices": [{"message": {"content": '{"headers":{"Set-Cookie":"session=outgoing-fixture"}}'}}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 2},
        }

    monkeypatch.setattr(models, "_transport", reply)
    answer, _ = models.generate(
        context(), "model", {"headers": "Cookie: session=incoming-fixture; theme=dark"}
    )
    assert "incoming-fixture" not in str(sent)
    assert "outgoing-fixture" not in str(answer)


def test_operation_budget_counts_batches_and_caps_gateway_output(monkeypatch):
    sent = []

    def reply(url, body, _key):
        sent.append(body)
        if url.endswith("/embeddings"):
            return {"data": [{"index": 0, "embedding": [1]}]}
        return {
            "choices": [{"message": {"content": "{}"}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 2},
        }

    monkeypatch.setattr(models, "_transport", reply)
    ctx = context(llm_max_input_bytes_per_operation=10, llm_max_output_tokens=2)
    models.embed(ctx, "encoder", ["한글"])
    with pytest.raises(DomainError, match="budget"):
        models.embed(ctx, "encoder", ["한글"])
    assert len(sent) == 1
    models.generate(context(llm_max_output_tokens=2), "writer", "question")
    assert sent[-1]["max_completion_tokens"] == 2
    with pytest.raises(DomainError):
        models.generate(context(llm_max_output_tokens=1), "writer", "question")


def test_embedding_rejects_a_gateway_response_labelled_with_another_model(monkeypatch):
    monkeypatch.setattr(
        models,
        "_transport",
        lambda *_: {
            "model": "other-encoder",
            "data": [{"index": 0, "embedding": [1]}],
        },
    )
    with pytest.raises(DomainError):
        models.embed(context(), "requested-encoder", ["index input"])
