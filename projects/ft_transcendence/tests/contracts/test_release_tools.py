import hashlib
import importlib
import json
import runpy
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest


CHECKOUT = Path(__file__).resolve().parents[2]
SCRIPTS = CHECKOUT / "scripts"
MODEL = "src/crewloom_core/contracts/shared_schemas.py"


@pytest.fixture
def contract_git(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    exporter = importlib.import_module("export_contract")
    commit = "a" * 40
    blob = b"# committed source\r\n"

    def git(command, *, text=False):
        assert command[:3] == ["git", "-C", CHECKOUT]
        args = command[3:]
        if args[0] in ("status", "check-ref-format"):
            return ""
        if args[0] == "rev-parse":
            if args[-1] == f"{commit}^{{tree}}":
                return "c" * 40
            if args[-1] in ("HEAD", "refs/tags/core-contract-current^{commit}"):
                return commit
            if args[-1] == "refs/tags/core-contract-previous^{commit}":
                return "b" * 40
            raise subprocess.CalledProcessError(1, command)
        if args == ["show", f"{commit}:{MODEL}"]:
            assert not text
            return blob
        raise AssertionError(args)

    monkeypatch.setattr(exporter.subprocess, "check_output", git)
    return exporter, commit, blob


def test_release_manifest_identifies_tag_commit_and_exact_git_model(contract_git, tmp_path):
    exporter, commit, blob = contract_git
    exporter.export(CHECKOUT, tmp_path, None, release_tag="core-contract-current")
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["release_tag"] == "core-contract-current"
    assert manifest["commit"] == commit
    assert manifest["tree"] == "c" * 40
    assert manifest["migration_version"] == int(manifest["migrations"][-1].split("_")[0])
    assert manifest["migrations"] == sorted(p.name for p in (CHECKOUT / "src/crewloom_core/db/migrations").glob("*.sql"))
    assert manifest["sha256"]["shared_schemas.py"] == hashlib.sha256(blob).hexdigest()
    assert (tmp_path / "shared_schemas.py").read_bytes() == blob


@pytest.mark.parametrize("tag", ["core-contract-previous", "core-contract-absent"])
def test_other_release_tags_cannot_label_this_export(contract_git, tmp_path, tag):
    exporter, _, _ = contract_git
    with pytest.raises(SystemExit, match="tag"):
        exporter.export(CHECKOUT, tmp_path, None, release_tag=tag)
    assert not list(tmp_path.iterdir())


def test_sampler_supports_embedding_and_measures_same_sample_peaks(monkeypatch, tmp_path):
    batches = iter([
        [(80, 20), (10, 5), (5, 4)],
        [(20, 6), (70, 17), (5, 12)],
    ])

    def docker(command, *, text):
        assert command[0] == "docker"
        if command[1] == "stats":
            return "\n".join(json.dumps({"ID": role, "CPUPerc": f"{cpu}%", "MemUsage": f"{mem}MiB / 1GiB"})
                             for role, (cpu, mem) in zip(command[-3:], next(batches), strict=True))
        if "--type" in command:
            return f"{command[-1]} image true"
        return "true"

    times = iter([0, 1, 2])
    monkeypatch.setattr("time.monotonic", lambda: next(times))
    monkeypatch.setattr("time.sleep", lambda _: None)
    monkeypatch.setattr(subprocess, "check_output", docker)
    destination = tmp_path / "samples.json"
    monkeypatch.setattr(sys, "argv", [
        str(SCRIPTS / "sample_core_resources.py"), "--case", "embedding",
        "--api", "core-api", "--worker", "core-worker", "--postgres", "pg",
        "--provider", "test", "--generation-model", "none", "--embedding-model", "encoder",
        "--commit", "a" * 40, "--seconds", "2", "--host", "cf12-worker 8 CPU/16 GiB",
        "--dataset", "snapshot-7", "--requests", "3", "--output", str(destination),
    ])
    runpy.run_path(sys.argv[0], run_name="__main__")
    report = json.loads(destination.read_text(encoding="utf-8"))
    mib = 1024 ** 2
    assert report["case"] == "embedding"
    assert (report["host"], report["dataset"], report["requests"]) == ("cf12-worker 8 CPU/16 GiB", "snapshot-7", 3)
    assert (report["seconds"], report["interval"]) == (2, 1)
    for sample in report["samples"]:
        assert datetime.fromisoformat(sample["started_at"]) <= datetime.fromisoformat(sample["time"])
    assert report["per_service"]["api"] == {
        "mean_cpu_percent": 50, "peak_cpu_percent": 80, "peak_memory_bytes": 20 * mib,
    }
    assert report["per_service"]["worker"] == {
        "mean_cpu_percent": 40, "peak_cpu_percent": 70, "peak_memory_bytes": 17 * mib,
    }
    assert report["peak_sampled_core_bytes"] == 25 * mib
    assert report["peak_sampled_total_bytes"] == 35 * mib
