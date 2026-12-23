from fastapi.testclient import TestClient

from crewloom_core.api import app


def test_health_reports_process_liveness():
    with TestClient(app) as client:
        response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_interactive_docs_are_disabled():
    with TestClient(app) as client:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert client.get(path).status_code == 404, path
