from types import SimpleNamespace
import pytest
from crewloom_core.api.access import DomainError
from crewloom_core.config import Settings
from crewloom_core.worker import models


def settings(**kw):
    return SimpleNamespace(
        settings=Settings(llm_api_key="test-key", llm_base_url="https://gateway.invalid/v1", **kw)
    )


def test_gateway_masks_model_inputs_and_checks_embedding_order(monkeypatch):
    seen = []

    def transport(url, body, key):
        seen.append((url, body, key))
        return {"data": [{"index": 1, "embedding": [0, 1]}, {"index": 0, "embedding": [1, 0]}]}

    monkeypatch.setattr(models, "_transport", transport)
    assert models.embed(settings(), "embed", ["password=example", "second"], "default") == [[1, 0], [0, 1]]
    assert "example" not in str(seen[0][1])
    assert seen[0][0] == "https://gateway.invalid/v1/embeddings"
    with pytest.raises(DomainError):
        models.embed(settings(), "embed", ["ok"], "unregistered")


def test_generation_requires_json_and_real_usage(monkeypatch):
    ctx = settings()
    reply = {
        "choices": [{"message": {"content": '{"answer":"password=private"}'}}],
        "usage": {"prompt_tokens": 3, "completion_tokens": 2},
    }
    monkeypatch.setattr(models, "_transport", lambda *args: reply)
    data, usage = models.generate(ctx, "model", {"question": "read"}, credential_reference="default")
    assert data["answer"] == "password=[REDACTED]"
    assert usage == {"input_tokens": 3, "output_tokens": 2}
    reply.pop("usage")
    with pytest.raises(DomainError):
        models.generate(ctx, "model", "question")
