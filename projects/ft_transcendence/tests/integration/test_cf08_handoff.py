"""Capture the integration client's three decisions using actual Core HTTP responses."""

import json
import os
import subprocess
from pathlib import Path

from crewloom_core import api as core_api
from .phase_b import create_review, ok
from .test_reviews import revalidate_candidate


def capture(name, response, status):
    body = ok(response, status)
    target = os.environ.get("CREWLOOM_CF08_OUTPUT")
    if target:
        directory = Path(target)
        directory.mkdir(parents=True, exist_ok=True)
        source = Path(core_api.__file__).resolve().parent
        commit = subprocess.check_output(["git", "-C", source, "rev-parse", "HEAD"], text=True).strip()
        if subprocess.check_output(["git", "-C", source, "status", "--porcelain", "--", ":/src"]):
            raise RuntimeError("CF-08 captures require committed Core source")
        sample = {
            "commit": commit,
            "method": response.request.method,
            "path": response.request.url.path,
            "status": response.status_code,
            "response": body,
        }
        (directory / f"{name}.json").write_text(
            json.dumps(sample, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
    return body


def test_wait_for_verification_and_human_review(api, run_setup):
    stamp = capture("checks-in-progress", api("GET", run_setup["path"] + "/stamp"), 409)
    assert stamp["details"]["reason"] == "CHECKS_IN_PROGRESS"


def test_wait_for_pending_review(api, verified_run):
    created = create_review(api, verified_run["stamp"])
    current = capture("wait-for-review", api("GET", "/reviews/" + created["review_id"]), 200)
    assert current["decision"] == "PENDING" and not current["integration_ready"]


def test_request_fresh_review_on_overlapping_changes(api, verified_run, approved_review):
    result = revalidate_candidate(api, approved_review, verified_run, "src/export.py", False)
    current = capture("reapproval-required", api("GET", "/reviews/" + approved_review["review_id"]), 200)
    assert result["reuse_assessment"]["verdict"] == "REAPPROVAL_REQUIRED"
    assert not current["approval_valid"] or not current["integration_ready"]
    response = api("POST", "/reviews", {
        "task_node_id": verified_run["request"]["task_node_id"],
        "verification_id": current["latest_candidate_stamp"]["verification_id"],
    })
    fresh = capture("new-review", response, 201)
    assert fresh["review_round"] == 2 and fresh["decision"] == "PENDING"


def test_prepare_after_reusable_approval(api, verified_run, approved_review):
    result = revalidate_candidate(api, approved_review, verified_run, "src/independent.py", False)
    assert result["reuse_assessment"]["verdict"] == "REUSABLE"
    current = capture("approval-reusable", api("GET", "/reviews/" + approved_review["review_id"]), 200)
    assert current["integration_ready"]
    stamp = current["latest_candidate_stamp"]
    ok(api("POST", f"/repositories/{verified_run['repo']}/probe-result", {
        "object_format": "sha1", "state": "READY", "capabilities": ["VERIFICATION", "REF_CAS", "FENCE"],
    }, headers=verified_run["headers"]("adapter")))
    response = api("POST", "/merge-operations/prepare", {
        "review_id": current["review_id"],
        "verification_id": stamp["verification_id"],
        "expected_target_head_sha": stamp["expected_target_head_sha"],
    }, reviewer=True)
    assert capture("prepare", response, 201)["state"] == "PREPARED"
