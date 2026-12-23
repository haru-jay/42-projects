"""Compare V-34 and current worker/builder hashes with this checkout's contracts.

Run with the web workspace's locked Python environment on Linux. Supply the two
sha256: IDs from docker image inspect --format '{{.Id}}' on the Docker host.
The builder processes a Git definition. Its image-build boundary supplies these
IDs and its READY write is captured before persistence. No services are started.
Exit 1 means the report contains a contract mismatch.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch
from uuid import UUID

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "src"))
from crewloom_core.contracts.shared_schemas import CandidateImpactEvidence, EnvironmentDigestInput, canonical_hash


def git(repo, *args):
    env = os.environ | {"GIT_AUTHOR_DATE": "2020-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2020-01-01T00:00:00Z"}
    return subprocess.check_output(["git", "-C", repo, *args], env=env, text=True).strip()


def v34_cases(web):
    from crewloom_common.canonical_json import canonical_hash as web_hash

    path = web / "validation/experiments/V-34/results/cases.json"
    rows = []
    for case in json.loads(path.read_text(encoding="utf-8")):
        model = CandidateImpactEvidence if case["case"].startswith("r02_") else EnvironmentDigestInput
        payload = model.model_validate(case["core_input"]).model_dump(mode="json", exclude={"evidence_hash"})
        digest = canonical_hash(payload)
        rows.append({"case": case["case"], "core_hash": digest,
                     "matches_archived_expected": digest == case["expected_sha256"] == web_hash(payload),
                     "matches_archived_external": digest == case["external_hash"]})
    if len(rows) != 7:
        raise ValueError("Expected the seven published V-34 cases")
    return rows


def commit(repo, message):
    git(repo, "add", ".")
    git(repo, "commit", "-qm", message)
    return git(repo, "rev-parse", "HEAD")


def worker_sample(repo, git_dir):
    from crewloom_worker.coordinator.reuse_analysis import (
        ReuseInput, StoredReport, canonical_json, generate_document, impact_evidence,
    )
    from pydantic import ValidationError

    (repo / "app.py").write_text("value = 1\n", encoding="utf-8")
    base = commit(repo, "base")
    (repo / "old.txt").write_text("old\n", encoding="utf-8")
    old = commit(repo, "previous review target")
    git(repo, "switch", "-qc", "target", base)
    (repo / "new.txt").write_text("new\n", encoding="utf-8")
    current = commit(repo, "current target")
    git(repo, "switch", "-qc", "source", base)
    (repo / "app.py").write_text("value = 2\n", encoding="utf-8")
    source = commit(repo, "source change")
    git(repo, "switch", "-q", "target")
    git(repo, "merge", "-q", "--no-ff", "-m", "candidate", source)
    candidate = git(repo, "rev-parse", "HEAD")
    item = ReuseInput("request", "attempt", 1, "project", "pool", "repo", "target", "run", "review",
                      base, old, current, source, candidate)
    document = generate_document(git_dir, item, datetime(2020, 1, 1, tzinfo=UTC))
    raw_hash = hashlib.sha256(canonical_json(document)).hexdigest()
    wire = impact_evidence(item, StoredReport("probe-report", raw_hash, document))
    basis = {key: value for key, value in wire.items() if key != "evidence_hash"}
    for optional_list in ("analyzed_relations", "uncovered_paths"):
        basis.setdefault(optional_list, [])
    expected = canonical_hash(basis)
    try:
        CandidateImpactEvidence.model_validate(wire)
        accepted = True
    except ValidationError:
        accepted = False
    correct_scope = (
        (wire["source_commit_sha"], wire["previous_target_head_sha"], wire["current_target_head_sha"],
         wire["candidate_commit_sha"]) == (source, old, current, candidate)
        and wire["target_is_descendant"] is False
        and sorted(wire["target_changed_paths"]) == ["new.txt", "old.txt"]
    )
    return {"analysis_document": document, "report_sha256": raw_hash, "wire": wire, "core_hash": expected,
            "commits_and_target_diff_match_git": correct_scope,
            "passed": accepted and correct_scope and expected == wire["evidence_hash"]}


def builder_sample(repo, project, runtime, service, limits):
    from crewloom_builder.backend import BuiltImage, EnvironmentImages
    from crewloom_builder.queue import BuilderWorker, ClaimedJob
    from crewloom_builder.settings import Settings

    directory = repo / ".devcontainer"
    directory.mkdir(exist_ok=True)
    config = {"dockerComposeFile": "compose.yaml", "service": "app",
              "workspaceFolder": "/workspaces/검증", "containerUser": "tester"}
    (directory / "devcontainer.json").write_text(json.dumps(config), encoding="utf-8")
    db = {"image": service, "entrypoint": None, "command": ["serve", "--port", "5432"],
          "environment": {"Z": "테스트", "EMPTY": ""}, "healthcheck": {"test": ["CMD", "ping"], "retries": 2, "disable": False},
          **limits}
    compose = {"services": {"app": {"image": runtime}, "db": db, "cache": {"image": service, "entrypoint": []}}}
    (directory / "compose.yaml").write_text(json.dumps(compose), encoding="utf-8")
    sha = commit(repo, "environment definition")
    settings = Settings(DATABASE_URL="unused", ARTIFACTS_DIR=repo / "logs", REPOS_DIR=repo)
    images = EnvironmentImages(runtime, runtime, {name: BuiltImage(service, service) for name in ("db", "cache")})
    backend = Mock(spec_set=["build_environment"])
    backend.build_environment.return_value = images
    worker = BuilderWorker(None, backend, settings)
    job = ClaimedJob("environment", UUID(int=2), project, {
        "claimed_by": "probe", "source_commit_sha": sha, "definition_hash": git(repo, "rev-parse", "HEAD:.devcontainer"),
    })
    with patch.object(worker, "_record_env_ready") as ready:
        worker._process_environment(job, claim_lost=Event(), stop_event=Event())
    ready.assert_called_once()
    observed = ready.call_args.kwargs
    expected = EnvironmentDigestInput(
        runtime_image_digest=runtime.removeprefix("sha256:"),
        service_images={name: service.removeprefix("sha256:") for name in ("db", "cache")},
        service_configs={"cache": {"entrypoint": []}, "db": {
            "command": ["serve", "--port", "5432"], "environment": ["EMPTY=", "Z=테스트"],
            "healthcheck": '{"disable":false,"retries":2,"test":["CMD","ping"]}',
        }},
        execution_config={"workspaceFolder": "/workspaces/검증", "containerUser": "tester"},
    ).model_dump(mode="json")
    expected_hash = canonical_hash(expected)
    observed_images = {entry["name"]: entry["image_id"] for entry in observed["service_specs"]}
    ids_match = observed["images"].environment_image_id == runtime and observed_images == {"cache": service, "db": service}
    return {"git_commit": sha, "service_specs": observed["service_specs"], "core_input": expected,
            "builder_hash": observed["digest"], "core_hash": expected_hash, "image_ids_match": ids_match,
            "passed": ids_match and observed["digest"] == expected_hash}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--web-root", required=True, type=Path)
    parser.add_argument("--runtime-image-id", required=True)
    parser.add_argument("--service-image-id", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if not all(re.fullmatch(r"sha256:[0-9a-f]{64}", value) for value in (args.runtime_image_id, args.service_image_id)):
        parser.error("expected full Docker image IDs")
    web = args.web_root.resolve()
    sys.path[:0] = [str(web / package / "src") for package in ("packages/common-py", "services/worker", "services/builder")]
    cases = v34_cases(web)
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        project = UUID(int=1)
        git_dir = root / "projects" / str(project) / "repo.git"
        git_dir.parent.mkdir(parents=True)
        git(root, "init", "-q", "-b", "previous", "--separate-git-dir", str(git_dir))
        # Keep the detached Git directory and local builder logs outside tracked content.
        (root / ".gitignore").write_text("/projects/\n/logs/\n", encoding="utf-8")
        for key, value in (("user.name", "Probe"), ("user.email", "probe@example.invalid"),
                           ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
            git(root, "config", key, value)
        worker = worker_sample(root, git_dir)
        builder = builder_sample(root, project, args.runtime_image_id, args.service_image_id,
                                 {"cpus": 0.125, "mem_limit": "128m", "pids_limit": 64})
        adjusted = builder_sample(root, project, args.runtime_image_id, args.service_image_id,
                                  {"cpus": 0.2, "mem_limit": "160m", "pids_limit": 80})
    stable = builder["builder_hash"] == adjusted["builder_hash"]
    report = {"core_commit": git(CORE, "rev-parse", "HEAD"), "web_commit": git(web, "rev-parse", "HEAD"),
              "runtime_image_id": args.runtime_image_id, "service_image_id": args.service_image_id,
              "v34": cases, "worker": worker, "builder": builder, "builder_changed_limits": adjusted,
              "unchanged_hash_after_resource_limits": stable}
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"V-34 {sum(row['matches_archived_expected'] for row in cases)}/7; "
          f"worker matches contract: {worker['passed']}; builder matches contract: {builder['passed']}")
    passed = all(row["matches_archived_expected"] for row in cases) and worker["passed"]
    return 0 if passed and builder["passed"] and adjusted["passed"] and stable else 1


if __name__ == "__main__":
    raise SystemExit(main())
