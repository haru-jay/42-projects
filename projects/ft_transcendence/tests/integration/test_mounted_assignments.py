"""Exercise the packaged API with a read-only assignment directory and process restart."""

import json
import os
import socket
import subprocess
import time
from uuid import uuid4

import httpx2
import pytest

from .phase_b import service_headers
from . import service_scopes


def test_packaged_api_observes_assignment_replacement_and_recovery(run_setup, pool_id, tmp_path):
    image = os.environ.get("CREWLOOM_TEST_API_IMAGE")
    if not image:
        pytest.skip("Set CREWLOOM_TEST_API_IMAGE on a Linux Docker host with the test database")
    grants = {
        "integration-coordinator": {
            "key": "test-coordinator", "capabilities": ["execution-read", "run-coordinate", "event-consumer"],
            "pool_ids": [pool_id], "repository_ids": [run_setup["repo"]],
        },
        "image-cleanup": {
            "key": "test-cleanup", "capabilities": ["environment-digest-read"], "pool_ids": [pool_id],
        },
    }
    # Docker runs the API as uid 65532. Every mount below is read-only inside the API.
    service_scopes.assign(pool_id, "phase-b:integration-coordinator", "phase-b:image-cleanup")
    directory = tmp_path / "assignments"
    directory.mkdir(mode=0o755)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    name = "crewloom-assignments-" + uuid4().hex
    env = os.environ | {
        "CORE_DATABASE_URL": os.environ["CREWLOOM_TEST_RUNTIME_DATABASE_URL"],
        "CORE_PHASE_B_CREDENTIALS": json.dumps(grants),
    }
    run_id = run_setup["run"]["run_id"]
    path = f"/internal/v1/pools/{pool_id}"
    run_path = path + run_setup["path"]
    headers = service_headers("coordinator")
    cleanup = service_headers("cleanup")

    def publish(data):
        staging = directory / "next"
        staging.write_text(json.dumps(data), encoding="utf-8")
        staging.replace(directory / "current.json")

    def wait_ready(client):
        for _ in range(100):
            try:
                if client.get("/readyz").status_code == 200:
                    return
            except httpx2.TransportError:
                pass
            time.sleep(0.1)
        pytest.fail("Packaged API did not become ready")

    subprocess.run([
        "docker", "run", "--detach", "--name", name, "--network", "host",
        "--mount", f"type=bind,src={directory.resolve()},dst=/assignments,readonly",
        "-e", "CORE_DATABASE_URL", "-e", "CORE_PHASE_B_CREDENTIALS",
        "-e", "CORE_PHASE_B_ASSIGNMENTS_FILE=/assignments/current.json",
        image, "uvicorn", "crewloom_core.api:app", "--host", "127.0.0.1", "--port", str(port),
    ], check=True, capture_output=True, env=env)
    try:
        with httpx2.Client(base_url=f"http://127.0.0.1:{port}", timeout=5) as client:
            wait_ready(client)
            mounts = json.loads(subprocess.check_output(["docker", "inspect", name]))[0]["Mounts"]
            assert any(m["Destination"] == "/assignments" and not m["RW"] for m in mounts)
            assert client.get(run_path, headers=headers).status_code == 503
            (directory / "current.json").write_text("{", encoding="utf-8")
            assert client.get(run_path, headers=headers).status_code == 503
            assert client.get(path + "/events", headers=headers).status_code == 200
            digests = path + "/test-suites/protected-environment-digests"
            response = client.get(digests, headers=cleanup)
            assert response.status_code == 200 and response.json()["items"] == ["a" * 64]
            assert client.get(digests, headers=headers).status_code == 403
            assert client.get(run_path, headers=cleanup).status_code == 403
            publish({})
            assert client.get(run_path, headers=headers).status_code == 403
            publish({"integration-coordinator": [run_id]})
            response = client.get(run_path, headers=headers)
            assert response.status_code == 200 and response.json()["run_id"] == run_id
            subprocess.run(["docker", "restart", name], check=True, capture_output=True)
            wait_ready(client)
            response = client.get(run_path, headers=headers)
            assert response.status_code == 200 and response.json()["run_id"] == run_id
            publish({})
            assert client.get(run_path, headers=headers).status_code == 403
            (directory / "current.json").unlink()
            assert client.get(run_path, headers=headers).status_code == 503
    finally:
        subprocess.run(["docker", "rm", "--force", name], check=True, capture_output=True)
