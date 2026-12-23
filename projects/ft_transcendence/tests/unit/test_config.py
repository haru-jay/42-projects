import os

import pytest

from crewloom_core.config import Settings


@pytest.fixture(autouse=True)
def isolate_settings(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in tuple(os.environ):
        if name.upper() in {"CORE_DATABASE_URL", "CORE_LLM_API_KEY"}:
            monkeypatch.delenv(name)


def test_empty_settings_work_without_external_services(monkeypatch, tmp_path):
    (tmp_path / ".env").write_text(
        "CORE_DATABASE_URL=\nBACKEND_SETTING=test\n", encoding="utf-8"
    )
    monkeypatch.setenv("CORE_LLM_API_KEY", "")

    settings = Settings()

    assert settings.database_url is None
    assert settings.llm_api_key is None


def test_environment_overrides_dotenv_and_masks_secrets(monkeypatch, tmp_path):
    dsn = "postgresql://core_app:test-only-password@localhost/crewloom"
    (tmp_path / ".env").write_text(
        f"CORE_DATABASE_URL={dsn}\nCORE_LLM_API_KEY=from-file\n", encoding="utf-8"
    )
    monkeypatch.setenv("CORE_LLM_API_KEY", "from-environment")

    settings = Settings()

    assert settings.database_url.get_secret_value() == dsn
    assert settings.llm_api_key.get_secret_value() == "from-environment"
    for rendered in (repr(settings), settings.model_dump_json()):
        assert "test-only-password" not in rendered
        assert "from-environment" not in rendered
