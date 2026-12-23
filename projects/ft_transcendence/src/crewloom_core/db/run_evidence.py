"""The same immutable submissions and current scan verdicts drive reads and stamping."""

from dataclasses import dataclass

from psycopg.rows import dict_row

from crewloom_core import artifact_service
from crewloom_core.api.access import forbidden, missing, role_allows
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import artifacts
from crewloom_core.db.knowledge import conflict


@dataclass(frozen=True)
class ScannedFile:
    state: str
    readable_id: str | None = None
    digest: str | None = None


def scan_states(ctx, ids):
    rows = ctx.db.execute("""
        SELECT a.artifact_id, a.kind, a.content_digest, a.redaction_state, latest.report,
               copy.artifact_id, copy.content_digest
        FROM core.artifact_catalog a
        LEFT JOIN LATERAL (
            SELECT report FROM core.redaction_reports WHERE artifact_id=a.artifact_id
            ORDER BY created_at DESC LIMIT 1
        ) latest ON true
        LEFT JOIN core.artifact_catalog copy
          ON copy.artifact_id=latest.report->>'sanitized_artifact_id' AND copy.pool_id=a.pool_id
          AND copy.kind='SANITIZED' AND copy.redaction_state='CLEAN'
        WHERE a.pool_id=%s AND a.artifact_id=ANY(%s) AND a.kind IN ('EVIDENCE','TEST_LOG')
    """, (ctx.pool_id, list(ids)))
    states = {}
    for ident, kind, digest, state, report, copy_id, copy_digest in rows:
        if state == "QUARANTINED":
            states[ident] = ScannedFile(state)
        elif not report or report["rule_version"] != artifacts._rule_version(kind) or report["state"] != state:
            states[ident] = ScannedFile("PENDING")
        elif state == "CLEAN":
            states[ident] = ScannedFile(state, ident, digest)
        elif state == "REDACTED" and copy_id:
            states[ident] = ScannedFile(state, copy_id, copy_digest)
        else:
            states[ident] = ScannedFile("PENDING")
    if states.keys() != set(ids):
        raise missing()
    return states


def history(ctx, run_id):
    with ctx.db.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute("""
            SELECT evidence_id, run_id, check_id, actor_user_id, recorded_at,
                   reused_from_evidence_id, replaces_evidence_id,
                   payload->>'outcome' AS outcome, payload->>'comment' AS comment,
                   payload->>'attested_scope_hash' AS attested_scope_hash,
                   payload->>'evidence_artifact_id' AS evidence_artifact_id
            FROM core.manual_evidence WHERE run_id=%s ORDER BY recorded_at,evidence_id
        """, (run_id,)).fetchall()
    return [s.ManualEvidenceDetail(**row) for row in rows]


def current_manual(records):
    replaced = {item.replaces_evidence_id for item in records}
    return [item for item in records if item.evidence_id not in replaced]


def require_replacement(ctx, run_id, payload):
    current = next((e for e in current_manual(history(ctx, run_id)) if e.check_id == payload.check_id), None)
    if not current and payload.replaces_evidence_id is None:
        return
    if (not current or current.evidence_id != payload.replaces_evidence_id
            or current.attested_scope_hash != payload.attested_scope_hash
            or artifacts.source(ctx, current.evidence_artifact_id)[2] != "QUARANTINED"):
        raise conflict("Only the current quarantined manual evidence can be replaced")


@dataclass
class Evidence:
    result: s.TrustedVerificationResult | None
    checks: list[s.CheckResult]
    manual: list[s.ManualEvidenceDetail]
    files: dict[str, ScannedFile]

    def failure(self, check):
        if check.outcome != "PASSED":
            return check.outcome
        if check.evidence_kind == "AUTOMATED":
            if self.result.exit_code:
                return "NONZERO_EXIT"
            if not self.result.clean_checkout:
                return "UNCLEAN_CHECKOUT"
            if "QUARANTINED" in self.states(check):
                return "EVIDENCE_QUARANTINED"
        return None

    def states(self, check):
        states = {self.files[check.evidence_artifact_id].state}
        if check.evidence_kind == "AUTOMATED":
            states.add(self.files[self.result.log_artifact_id].state)
        return states

    def pending(self, plan):
        ready = {c.check_id for c in self.checks if self.states(c) <= {"CLEAN", "REDACTED"}}
        return sorted(c.check_id for c in plan.definition.checks if c.check_id not in ready)

    def schedule(self, ctx):
        pending = [ident for ident, file in self.files.items() if file.state == "PENDING"]
        if pending:
            ctx.db.execute("""
                UPDATE core.artifact_catalog SET evidence_scan_due_at=clock_timestamp()
                WHERE pool_id=%s AND artifact_id=ANY(%s) AND evidence_scan_due_at IS NULL
            """, (ctx.pool_id, pending))

    def view(self, ctx, run, plan):
        details = role_allows(ctx.role, "DEVELOPER")
        checks = []
        for check in self.checks:
            ident = check.evidence_artifact_id
            checks.append(s.RunCheckView(
                check_id=check.check_id, outcome=check.outcome, evidence_kind=check.evidence_kind,
                evidence_artifact_id=ident if details else None,
                redaction_state=self.files[ident].state if details else None,
                failure_reason=self.failure(check) if details else None,
            ))
        terminal = run.status in ("CANCELLED", "COMPLETED", "FAILED")
        return s.VerificationResultsView(
            run_id=run.run_id, status=run.status, checks=checks,
            pending_check_ids=[] if terminal else self.pending(plan),
            manual_evidence=self.manual if role_allows(ctx.role, "REVIEWER") else None,
            log_artifact_id=self.result.log_artifact_id if self.result and details else None,
        )

    def content(self, ctx, artifact_id, check_id):
        if check_id is None:
            if not self.result or self.result.log_artifact_id != artifact_id:
                raise missing()
        else:
            check = next((c for c in self.checks if c.check_id == check_id), None)
            if not check or check.evidence_artifact_id != artifact_id:
                raise missing()
        if not role_allows(ctx.role, "REVIEWER"):
            # A manual file must not become readable via a second automated reference.
            if ctx.db.execute("""
                SELECT 1 FROM core.manual_evidence WHERE payload->>'evidence_artifact_id'=%s LIMIT 1
            """, (artifact_id,)).fetchone():
                raise forbidden()
        file = self.files[artifact_id]
        if not file.readable_id:
            raise forbidden()
        return artifact_service.read_bytes(ctx, file.readable_id, file.digest)


def collect(ctx, run_id):
    row = ctx.db.execute("SELECT result FROM core.verification_results WHERE run_id=%s", (run_id,)).fetchone()
    result = s.TrustedVerificationResult.model_validate(row[0]) if row and row[0]["executed"] else None
    checks = list(result.checks) if result else []
    records = history(ctx, run_id)
    for item in current_manual(records):
        checks.append(s.CheckResult(check_id=item.check_id, outcome=item.outcome, evidence_kind="MANUAL",
                                    evidence_artifact_id=item.evidence_artifact_id))
    ids = {c.evidence_artifact_id for c in checks}
    if result:
        ids.add(result.log_artifact_id)
    return Evidence(result, sorted(checks, key=lambda c: c.check_id), records, scan_states(ctx, ids))
