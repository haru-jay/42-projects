"""Run-scoped evidence projection, storage access and delayed verification."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import os
from uuid import uuid4

import psycopg
import pytest

from crewloom_core.artifact_service import exchange
from .phase_b import ok, scan, service_headers, start_with_report
from .test_artifacts import worker


MANUAL = dict(check_id="read", evidence_kind="MANUAL", scope="CANDIDATE",
              instruction="Read the export", node_id="contract", criterion_id="utf8")


@pytest.fixture
def member(api, actor_headers, sync_headers):
    def sync(role, revision=1, user="viewer"):
        ok(api("POST", "/actors/sync", {
            "membership_revision": revision,
            "actor": {"user_id": user, "display_name": "Test", "role": role},
        }, headers=sync_headers()))
        return actor_headers(user, role, revision)
    return sync


@pytest.fixture
def evidence(api, run_setup, worker, monkeypatch, pool_body):
    # The candidate fixture uses in-memory classification. Serve actual evidence over HTTP.
    monkeypatch.setattr("crewloom_core.artifact_service.exchange", exchange)
    monkeypatch.setenv("CORE_SERVICE_KEY_WORKER", "test-artifact-worker")
    report = start_with_report(api, run_setup)
    path = run_setup["path"]

    def register(raw, kind="EVIDENCE"):
        artifact = str(uuid4())
        worker[0][artifact] = raw
        ok(api("POST", "/artifacts", {
            "artifact_id": artifact, "content_hash": sha256(raw).hexdigest(), "kind": kind,
            "storage_reference": f"raw/{pool_body['project_id']}/{artifact}",
            "repository_id": run_setup["repo"], "commit_sha": report["candidate_commit_sha"],
        }, headers=service_headers("artifact-worker")), 201)
        return artifact

    def submit():
        return api("PUT", path + "/result", report, headers=service_headers("control"))

    log = report["log_artifact_id"]
    auto = report["checks"][0]["evidence_artifact_id"]
    worker[0][log] = worker[0][auto] = b"{}"
    return path, report, register, submit


def content(path, artifact, check=None):
    suffix = f"?check_id={check}" if check else ""
    return f"{path}/artifacts/{artifact}/content{suffix}"


def test_core_worker_finishes_without_an_external_scan_callback(api, evidence, pool_id, worker, monkeypatch):
    from crewloom_core.config import Settings
    from crewloom_core.worker import evidence as scanner

    path, report, register, submit = evidence
    artifact = register(b"token=secret-fixture")
    report["checks"][0]["evidence_artifact_id"] = artifact
    assert ok(submit())["status"] == "WAITING_EVIDENCE"
    worker[2].add(artifact)
    if runtime := os.getenv("CREWLOOM_TEST_RUNTIME_DATABASE_URL"):
        monkeypatch.setenv("CORE_DATABASE_URL", runtime)
    settings = Settings()
    for _ in range(2):
        assert scanner.run_once(settings, pool_id=pool_id)
    assert ok(api("GET", path))["status"] == "WAITING_EVIDENCE"
    assert api("GET", path + "/stamp").status_code == 409
    worker[2].clear()
    with psycopg.connect(settings.database_url.get_secret_value()) as db:
        db.execute("UPDATE core.artifact_catalog SET evidence_scan_due_at=now() WHERE artifact_id=%s",
                   (artifact,))
    assert scanner.run_once(settings, pool_id=pool_id)
    assert ok(api("GET", path + "/results"))["checks"][0]["redaction_state"] == "REDACTED"
    assert ok(api("GET", path))["status"] == "COMPLETED"
    assert not scanner.run_once(settings, pool_id=pool_id)


def test_read_access_rechecks_the_bound_context(api, evidence, member, database_url, pool_id):
    path, report, register, submit = evidence
    dev = member("DEVELOPER")
    log = report["log_artifact_id"]
    scan(api, log)
    ok(submit())
    urls = (path + "/results", content(path, log))
    for url in urls:
        assert api("GET", url, headers=dev).status_code == 200
    with psycopg.connect(database_url) as db:
        db.execute("UPDATE core.knowledge_nodes SET min_role='OWNER' WHERE pool_id=%s AND node_id='root'",
                   (pool_id,))
    for url in urls:
        assert api("GET", url, headers=dev).status_code in (403, 404)
        assert api("GET", url).status_code == 200


def test_cached_report_cannot_certify_a_missing_copy(api, evidence, database_url):
    path, report, register, submit = evidence
    artifact = register(b"token=fixture-secret")
    report["checks"][0]["evidence_artifact_id"] = artifact
    scan(api, report["log_artifact_id"])
    copy = scan(api, artifact)["sanitized_artifact_id"]
    with psycopg.connect(database_url) as db:
        db.execute("DELETE FROM core.artifact_catalog WHERE artifact_id=%s", (copy,))
    assert ok(submit())["status"] == "WAITING_EVIDENCE"
    assert api("GET", content(path, artifact, "auto")).status_code == 403
    assert scan(api, artifact)["sanitized_artifact_id"] == copy
    assert ok(api("GET", path))["status"] == "COMPLETED"


def test_pending_then_masked_copy_only_and_single_stamp(api, evidence, member, worker, database_url):
    path, report, register, submit = evidence
    dev = member("DEVELOPER")
    guest = member("GUEST", user="guest")
    log = report["log_artifact_id"]
    artifact = register(b"release log\npassword=never-return-this")
    report["checks"][0]["evidence_artifact_id"] = artifact
    results = path + "/results"
    assert ok(api("GET", results))["pending_check_ids"] == ["auto"]
    assert api("GET", results, headers=service_headers("artifact-worker")).status_code == 403
    assert api("GET", results, headers=service_headers("session")).status_code == 403
    assert ok(submit())["status"] == "WAITING_EVIDENCE"
    assert api("GET", path + "/stamp").status_code == 409
    basic = ok(api("GET", results, headers=guest))
    assert basic == dict(run_id=report["run_id"], status="WAITING_EVIDENCE", pending_check_ids=["auto"],
                         checks=[dict(check_id="auto", evidence_kind="AUTOMATED", outcome="PASSED")])
    detail = ok(api("GET", results, headers=dev))
    assert detail["checks"][0]["redaction_state"] == "PENDING"
    assert detail["log_artifact_id"] == log
    url = content(path, artifact, "auto")
    assert api("GET", url, headers=dev).status_code == 403
    assert api("GET", content(path, log), headers=dev).status_code == 403
    assert scan(api, artifact)["state"] == "REDACTED"
    assert api("GET", path + "/stamp").status_code == 409
    assert ok(api("GET", results))["pending_check_ids"] == ["auto"]
    with ThreadPoolExecutor(max_workers=2) as executor:
        reports = list(executor.map(lambda _: scan(api, log), range(2)))
    assert reports[0]["report_id"] == reports[1]["report_id"]
    assert ok(api("GET", results))["pending_check_ids"] == []
    assert ok(api("GET", path + "/stamp"))["checks"][0]["evidence_artifact_id"] == artifact
    with psycopg.connect(database_url) as db:
        assert db.execute("SELECT count(*) FROM core.verification_records WHERE run_id=%s",
                          (report["run_id"],)).fetchone() == (1,)
    assert api("GET", content(path, log), headers=dev).content == b"{}"
    assert api("GET", url, headers=dev).content == b"release log\npassword=[REDACTED]"
    assert api("GET", url, headers=dev | {"X-Model-Output": "1"}).status_code == 403
    assert api("GET", content(path, artifact), headers=dev).status_code == 404
    assert api("GET", content(path, artifact, "other"), headers=dev).status_code == 404
    assert api("GET", content(path, register(b"unrelated"), "auto"), headers=dev).status_code == 404
    assert api("GET", url, headers=guest).status_code == 403
    new_guest = member("GUEST", 2)
    for headers in (dev, new_guest):
        assert api("GET", url, headers=headers).status_code == 403
    worker[0][worker[1][0][1]["artifact_id"]] = b"tampered"
    assert api("GET", url).status_code == 403


@pytest.mark.parametrize("failed", [True, False])
def test_failed_check_and_automatic_quarantine_are_terminal(api, evidence, member, failed):
    path, report, register, submit = evidence
    artifact = register(b"-----BEGIN PRIVATE KEY-----")
    report["checks"][0]["evidence_artifact_id"] = artifact
    if failed:
        report["checks"][0]["outcome"] = "FAILED"
    assert ok(submit())["status"] == ("FAILED" if failed else "WAITING_EVIDENCE")
    assert scan(api, artifact)["state"] == "QUARANTINED"
    assert ok(api("GET", path))["status"] == "FAILED"
    assert api("GET", path + "/stamp").status_code == 409
    assert api("GET", content(path, artifact, "auto")).status_code == 403
    result = ok(api("GET", path + "/results", headers=member("DEVELOPER")))
    assert result["checks"][0]["failure_reason"] == ("FAILED" if failed else "EVIDENCE_QUARANTINED")
    assert not result["pending_check_ids"]
    guest = ok(api("GET", path + "/results", headers=member("GUEST", 2)))
    assert "failure_reason" not in guest["checks"][0]
    assert "evidence_artifact_id" not in guest["checks"][0]


@pytest.mark.parametrize("run_setup", [[MANUAL]], indirect=True)
def test_replacement_keeps_history_requires_independence_and_rechecks_scope(api, evidence, member):
    path, report, register, submit = evidence
    dev = member("DEVELOPER")
    auto = report["checks"][0]["evidence_artifact_id"]
    scan(api, auto)
    scan(api, report["log_artifact_id"])
    assert ok(submit())["status"] == "WAITING_EVIDENCE"
    assert ok(api("GET", path + "/results"))["pending_check_ids"] == ["read"]
    bad = register(b"\xff")
    good = register(b"checked manually")
    command = dict(check_id="read", outcome="PASSED", evidence_artifact_id=bad, comment="private notes",
                   attested_scope_hash=ok(api("GET", path))["evidence_scope_hashes"]["read"])

    def post(body, **kwargs):
        return api("POST", path + "/manual-evidence", body, reviewer=True, **kwargs)

    first = ok(post(command))
    replacement = command | dict(replaces_evidence_id=first["evidence_id"], evidence_artifact_id=good)
    assert post(replacement).status_code == 409
    assert scan(api, bad)["state"] == "QUARANTINED"
    assert ok(api("GET", path))["status"] == "WAITING_EVIDENCE"
    assert post(command | {"evidence_artifact_id": good}).status_code == 409
    assert post(replacement | {"attested_scope_hash": "0" * 64}).status_code == 409
    assert post(replacement | {"replaces_evidence_id": str(uuid4())}).status_code == 409
    assert api("POST", path + "/manual-evidence", replacement).status_code == 403
    assert post(replacement, headers=dev).status_code == 403
    latest = ok(post(replacement, key="replace"))
    assert ok(post(replacement, key="replace")) == latest
    assert post(replacement).status_code == 409
    assert latest["replaces_evidence_id"] == first["evidence_id"]
    assert api("GET", path + "/stamp").status_code == 409
    assert scan(api, good)["state"] == "CLEAN"
    result = ok(api("GET", path + "/results", reviewer=True))
    assert [e["evidence_id"] for e in result["manual_evidence"]] == [first["evidence_id"], latest["evidence_id"]]
    assert result["manual_evidence"][1]["comment"] == "private notes"
    assert result["manual_evidence"][1]["actor_user_id"] == "reviewer"
    assert [c["evidence_artifact_id"] for c in result["checks"]] == [auto, good]
    assert ok(api("GET", path + "/stamp"))["checks"] == [
        dict(check_id="auto", evidence_kind="AUTOMATED", outcome="PASSED", evidence_artifact_id=auto),
        dict(check_id="read", evidence_kind="MANUAL", outcome="PASSED", evidence_artifact_id=good),
    ]
    detail = ok(api("GET", path + "/results", headers=dev))
    assert "manual_evidence" not in detail and detail["checks"][1]["evidence_artifact_id"] == good
    url = content(path, good, "read")
    assert api("GET", url, reviewer=True).content == b"checked manually"
    assert api("GET", url, headers=dev).status_code == 403
    assert api("GET", url, headers=member("DEVELOPER", 2, "reviewer")).status_code == 403


@pytest.mark.parametrize("binary", [b"%PDF-1.7\nreadable", b"GIF89aimage", b"<svg>text</svg>", b"\x89PNG\r\n"])
def test_unsupported_files_do_not_qualify_or_delay_unrelated_checks(api, evidence, binary):
    path, report, register, submit = evidence
    extra = register(binary)
    assert scan(api, extra)["state"] == "QUARANTINED"
    report["checks"][0]["evidence_artifact_id"] = extra
    assert submit().status_code == 409
    report["checks"][0]["evidence_artifact_id"] = register(b"plain text")
    for artifact in (report["checks"][0]["evidence_artifact_id"], report["log_artifact_id"]):
        scan(api, artifact)
    assert ok(submit())["status"] == "COMPLETED"
    assert api("GET", content(path, extra, "auto")).status_code == 404
