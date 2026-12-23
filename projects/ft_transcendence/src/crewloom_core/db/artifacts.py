"""Verify worker content and publish a report only after the sanitized copy exists."""
from hashlib import sha256
from uuid import uuid4
import re

from psycopg.types.json import Jsonb

from crewloom_core import artifact_service as storage
from crewloom_core.api.access import DomainError, forbidden, missing, role_allows
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.redactor import RULE_VERSION, scan_text


def _rule_version(kind):
    # Earlier scans did not distinguish text-compatible image and PDF files.
    return RULE_VERSION + "-evidence-1" if kind in ("EVIDENCE", "TEST_LOG") else RULE_VERSION


def _unsupported_evidence(identifier, raw):
    if identifier.lower().endswith((".pdf", ".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp",
                                    ".tif", ".tiff", ".bmp", ".heic", ".avif", ".ico")):
        return True
    header = raw[:1024].removeprefix(b"\xef\xbb\xbf").lstrip()
    return (
        b"%PDF-" in header
        or header.startswith((b"GIF87a", b"GIF89a", b"\x89PNG", b"\xff\xd8\xff", b"II*\0", b"MM\0*"))
        or header[8:12] == b"WEBP"
        or re.search(rb"<svg(?:\s|/|>)", raw, re.I) is not None
    )


def project_id(ctx):
    return ctx.db.execute("SELECT project_id FROM core.knowledge_pools WHERE pool_id=%s", (ctx.pool_id,)).fetchone()[0]


def require_drain_target(ctx, value):
    target = (ctx.pool_id, value.repository_id, value.commit_sha)
    pending, = ctx.db.execute("""
        SELECT (%s IN ('EVIDENCE','TEST_LOG') AND EXISTS (
            SELECT 1 FROM core.verification_runs WHERE (pool_id,repository_id,candidate_commit_sha)=(%s,%s,%s)
              AND state='RUNNING')) OR (%s='EVIDENCE' AND EXISTS (
            SELECT 1 FROM core.merge_operations WHERE (pool_id,repository_id,candidate_commit_sha)=(%s,%s,%s)
              AND state IN ('EXECUTING','RECONCILING','CANCEL_REQUESTED')))
    """, (value.kind, *target, value.kind, *target)).fetchone()
    if not pending:
        raise DomainError(409, s.ErrorCode.POOL_DELETING, "Only evidence for draining work can be registered")


def register(ctx, value):
    if (value.kind == "SANITIZED" or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9._-]*", value.artifact_id)
            or value.storage_reference != f"raw/{project_id(ctx)}/{value.artifact_id}"):
        raise DomainError(422, s.ErrorCode.VALIDATION_ERROR, "Invalid worker artifact reference")
    if value.repository_id:
        row = ctx.db.execute("SELECT object_format FROM core.repositories WHERE (pool_id,repository_id)=(%s,%s)",
                             (ctx.pool_id, value.repository_id)).fetchone()
        if not row:
            raise missing()
        if value.commit_sha and len(value.commit_sha) != {"sha1":40, "sha256":64}.get(row[0]):
            raise DomainError(422, s.ErrorCode.VALIDATION_ERROR, "Commit must match the probed repository format")
    elif value.commit_sha:
        raise DomainError(422, s.ErrorCode.VALIDATION_ERROR, "Repository required for a commit")
    created = ctx.db.execute("""
        INSERT INTO core.artifact_catalog (artifact_id,pool_id,content_digest,storage_reference,kind,
            repository_id,commit_sha,redaction_state,created_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,'PENDING',%s) ON CONFLICT DO NOTHING RETURNING 1
    """, (value.artifact_id, ctx.pool_id, value.content_hash, value.storage_reference, value.kind,
          value.repository_id, value.commit_sha, ctx.principal)).fetchone()
    if not created:
        old = source(ctx, value.artifact_id)
        if (value.content_hash, value.kind, value.repository_id, value.commit_sha) != (old[0],old[1],old[3],old[4]):
            raise DomainError(409, s.ErrorCode.RESULT_CONFLICT, "Artifact identity is immutable")
    return view(ctx, value.artifact_id)


def source(ctx, artifact_id):
    row = ctx.db.execute("""
        SELECT content_digest,kind,redaction_state,repository_id,commit_sha FROM core.artifact_catalog
        WHERE (pool_id,artifact_id)=(%s,%s)
    """, (ctx.pool_id, artifact_id)).fetchone()
    if not row:
        raise missing()
    return row


def check_document(ctx, artifact_id, *, importing=False):
    if ctx.principal == "worker":
        return
    rows = ctx.db.execute("""
        SELECT d.import_actor,d.min_role,n.min_role,n.archived FROM core.artifact_documents d
        LEFT JOIN core.node_visibility n ON n.pool_id=%s AND n.node_id=d.node_id
        WHERE d.artifact_id=%s
    """, (ctx.pool_id, artifact_id)).fetchall()
    if not rows:
        if role_allows(ctx.role, "ADMIN") or (importing and role_allows(ctx.role, "DEVELOPER")):
            return
    elif all(not archived and (role_allows(ctx.role, live_role) if live_role else
             (ctx.actor == actor or role_allows(ctx.role, "ADMIN")) and role_allows(ctx.role, minimum))
             for actor, minimum, live_role, archived in rows):
        return
    raise missing()


def view(ctx, artifact_id):
    digest, kind, state, _, _ = source(ctx, artifact_id)
    original = artifact_id
    if kind == "SANITIZED":
        parent = ctx.db.execute("""SELECT r.artifact_id FROM core.redaction_reports r
                                 JOIN core.artifact_catalog a USING (artifact_id)
                                 WHERE a.pool_id=%s AND r.report->>'sanitized_artifact_id'=%s LIMIT 1""",
                                (ctx.pool_id, artifact_id)).fetchone()
        if parent is None:
            raise missing()
        original = parent[0]
    check_document(ctx, original)
    if state in ("CLEAN", "REDACTED"):
        latest = ctx.db.execute("""
            SELECT report->>'rule_version', report->>'sanitized_artifact_id', a.kind
            FROM core.redaction_reports r JOIN core.artifact_catalog a USING(artifact_id)
            WHERE artifact_id=%s ORDER BY r.created_at DESC LIMIT 1
        """, (original,)).fetchone()
        if not latest or latest[0] != _rule_version(latest[2]) or (kind == "SANITIZED" and latest[1] != artifact_id):
            state = "PENDING"
    return s.ArtifactView(artifact_id=artifact_id, kind=kind, content_hash=digest, redaction_state=state)


def scan(ctx, artifact_id):
    digest, kind, current_state, _, _ = source(ctx, artifact_id)
    if kind == "SANITIZED":
        raise forbidden()
    saved = ctx.db.execute("""
        SELECT report FROM core.redaction_reports WHERE artifact_id=%s ORDER BY created_at DESC LIMIT 1
    """, (artifact_id,)).fetchone()
    version = _rule_version(kind)
    if saved and saved[0]["rule_version"] == version and saved[0]["state"] == current_state:
        cached = s.RedactionReportView.model_validate(saved[0])
        if cached.state != "REDACTED" or ctx.db.execute("""
            SELECT 1 FROM core.artifact_catalog WHERE pool_id=%s AND artifact_id=%s
            AND kind='SANITIZED' AND redaction_state='CLEAN'
        """, (ctx.pool_id, cached.sanitized_artifact_id)).fetchone():
            return cached
    identifier = None
    counts = {}
    categories = []
    try:
        raw = storage.read_bytes(ctx, artifact_id, digest)
        if kind in ("EVIDENCE", "TEST_LOG") and _unsupported_evidence(artifact_id, raw):
            raise DomainError(403, s.ErrorCode.SECRET_REVIEW_REQUIRED, "Unsupported evidence format")
        safe, counts = scan_text(raw.decode("utf-8"))
        encoded = safe.encode("utf-8")
        state = "CLEAN"
        if encoded != raw:
            state = "REDACTED"
            project = project_id(ctx)
            copy_id = "safe-" + s.canonical_hash([str(ctx.pool_id), artifact_id, digest, version, sha256(encoded).hexdigest()])
            storage.store_copy(ctx, artifact_id, copy_id, project, encoded)
            identifier = copy_id
    except UnicodeDecodeError:
        state, categories = "QUARANTINED", ["unsupported_encoding"]
    except DomainError as exc:
        if exc.code != s.ErrorCode.SECRET_REVIEW_REQUIRED:
            raise
        state, categories = "QUARANTINED", ["manual_review"]
    report = s.RedactionReportView(report_id=uuid4(), pool_id=ctx.pool_id, state=state, rule_version=version,
                                   sanitized_artifact_id=identifier, counts_by_category=dict(counts),
                                   replacement_count=sum(counts.values()), finding_categories=categories or sorted(counts))
    if identifier:
        ctx.db.execute("""
            INSERT INTO core.artifact_catalog (artifact_id,pool_id,content_digest,storage_reference,kind,
                redaction_state,created_by)
            VALUES (%s,%s,%s,%s,'SANITIZED','CLEAN','redactor') ON CONFLICT DO NOTHING
        """, (identifier,ctx.pool_id,sha256(encoded).hexdigest(), f"redacted/{project}/{sha256(identifier.encode()).hexdigest()}"))
        stored = source(ctx, identifier)
        if stored[:3] != (sha256(encoded).hexdigest(), "SANITIZED", "CLEAN"):
            raise DomainError(409, s.ErrorCode.RESULT_CONFLICT, "Stored copy has conflicting identity")
    ctx.db.execute("UPDATE core.artifact_catalog SET redaction_state=%s, evidence_scan_due_at=NULL WHERE pool_id=%s AND artifact_id=%s",
                   (state,ctx.pool_id,artifact_id))
    ctx.db.execute("INSERT INTO core.redaction_reports (report_id,artifact_id,report) VALUES (%s,%s,%s)",
                   (report.report_id,artifact_id,Jsonb(report.model_dump(mode="json"))))
    if kind in ("EVIDENCE", "TEST_LOG"):
        from crewloom_core.db.runs import reassess_evidence

        reassess_evidence(ctx, artifact_id)
    return report


def read_report(ctx, report_id):
    row = ctx.db.execute("""
        SELECT r.artifact_id,r.report FROM core.redaction_reports r JOIN core.artifact_catalog a USING (artifact_id)
        WHERE a.pool_id=%s AND r.report_id=%s
    """, (ctx.pool_id, report_id)).fetchone()
    if not row:
        raise missing()
    check_document(ctx, row[0])
    return s.RedactionReportView.model_validate(row[1])


def sanitized_text(ctx, artifact_id, *, repository_id=None, commit_sha=None, target_node_id=None):
    digest, kind, _, repo, commit = source(ctx, artifact_id)
    if kind != "SOURCE" or (repo, commit) != (repository_id, commit_sha):
        raise missing()
    check_document(ctx, artifact_id, importing=True)
    if target_node_id:
        ctx.db.execute("""INSERT INTO core.artifact_documents (artifact_id,node_id,import_actor,min_role)
                          VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING""", (artifact_id,target_node_id,ctx.actor,ctx.role))
    report = scan(ctx, artifact_id)
    if report.state == "QUARANTINED":
        raise DomainError(403, s.ErrorCode.SECRET_REVIEW_REQUIRED, "Source requires secret review")
    identifier = report.sanitized_artifact_id or artifact_id
    if report.sanitized_artifact_id:
        digest = source(ctx, identifier)[0]
    safe = storage.read_bytes(ctx, identifier, digest).decode("utf-8")
    return safe
