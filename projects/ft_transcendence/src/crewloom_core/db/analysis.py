"""Generate evidence-bound interpretations of immutable packs and verification records."""

from collections import defaultdict
import json
import re

from psycopg.types.json import Jsonb
from pydantic import Field

from crewloom_core import artifact_service
from crewloom_core.api.access import DomainError, missing, role_allows
from crewloom_core.api.model_output import project
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import artifacts, knowledge, packs, reviews, runs, verification
from crewloom_core.redactor import MASK
from crewloom_core.worker import jobs, models


class CriterionFinding(s.DriftFinding):
    criterion_id: s.Identifier


class DriftOutput(s.ContractModel):
    findings: list[CriterionFinding]


class Story(s.ContractModel):
    story_summary: str = Field(min_length=1, max_length=16000)
    visual_sequence_mermaid: str = Field(min_length=1, max_length=8000)
    checklist: list[s.SpecComplianceItem]


def _invalid(message):
    return DomainError(422, s.ErrorCode.VALIDATION_ERROR, message)


def _config(ctx, revision=None):
    from crewloom_core.db.rag import configuration

    return configuration(ctx, revision)


def _generate(ctx, config, prompt):
    safe = project(prompt)
    # A UTF-8 byte is a conservative upper bound on a byte-fallback tokenizer's tokens.
    encoded = json.dumps(safe, ensure_ascii=False).encode()
    if len(encoded) > config["max_context_tokens"]:
        raise _invalid("Analysis context exceeds the configured budget")
    return models.generate(
        ctx, config["generation_model"], safe, credential_reference=config["credential_reference"]
    )


def _check_snapshot(ctx, task_id, snapshot):
    pack = packs.read_pack(ctx, snapshot.context_pack_id)
    if pack.task_node_id != task_id:
        raise missing()
    if pack.pack_purpose != "ANALYSIS":
        raise _invalid("Drift requires an analysis context pack")
    repo = ctx.db.execute(
        """SELECT object_format FROM core.repositories
                             WHERE pool_id=%s AND repository_id=%s""",
        (ctx.pool_id, snapshot.repository_id),
    ).fetchone()
    if not repo:
        raise missing()
    length = {"sha1": 40, "sha256": 64}.get(repo[0])
    if any(len(sha) != length for sha in (snapshot.base_commit_sha, snapshot.head_commit_sha) if sha):
        raise _invalid("Snapshot commits must match the repository object format")
    if snapshot.source_artifact_id:
        _, kind, _, repo_id, sha = artifacts.source(ctx, snapshot.source_artifact_id)
        if (kind, repo_id, sha) != ("SOURCE", snapshot.repository_id, snapshot.head_commit_sha):
            raise missing()
        artifacts.check_document(ctx, snapshot.source_artifact_id, importing=True)
    return pack


def _safe_snapshot(snapshot):
    safe = s.CodeSnapshotPayload.model_validate(project(snapshot.model_dump(mode="json")))
    seen = set()
    for original, file in zip(snapshot.modified_files, safe.modified_files, strict=True):
        path = file.file_path
        if (
            path in seen
            or path != original.file_path
            or len(path) > 1024
            or re.search(r"[:\\\x00-\x1f\x7f]", path)
            or {"", ".", ".."}.intersection(path.split("/"))
        ):
            raise _invalid("Snapshot file paths must be distinct relative repository paths")
        seen.add(path)
        if any(
            before != after
            for before, after in (
                (original.content_at_commit, file.content_at_commit),
                (original.git_diff, file.git_diff),
            )
        ):
            file.content_redacted = True
        # The caller's redaction report is not an authority for model input.
        file.redaction_report_id = None
    # AST graphs are derived from sanitized source by the projection, never asserted by the caller.
    safe.extracted_ast_edges = []
    return safe


def request_drift(ctx, body):
    snapshot = _safe_snapshot(body.code_snapshot)
    _check_snapshot(ctx, body.task_node_id, snapshot)
    payload = {
        "task_node_id": body.task_node_id,
        "code_snapshot": snapshot.model_dump(mode="json"),
        "config_revision": _config(ctx)["revision"],
    }
    job_id = jobs.enqueue(ctx, "DRIFT", payload, fingerprint=s.canonical_hash(payload))
    return read_drift(ctx, job_id)


def read_drift(ctx, analysis_id):
    job = jobs.get(ctx, analysis_id)
    if job["kind"] != "DRIFT":
        raise missing()
    result = job["result"] or {}
    if ctx.actor == job["requested_by"]:
        authorize_job(ctx, job)
    else:
        # A reviewer follows a proposal to its published finding. Private inline submissions and the
        # requester's pack contents remain outside this projection. Check all sources on every read.
        data = job["payload"]
        snapshot = s.CodeSnapshotPayload.model_validate(data["code_snapshot"])
        if (
            not role_allows(ctx.role, "REVIEWER")
            or job["state"] != "READY"
            or not result.get("proposal_ids")
            or not snapshot.source_artifact_id
            or snapshot.modified_files
        ):
            raise missing()
        packs.task_requirements(ctx, data["task_node_id"])
        packs._visible_items(ctx, snapshot.context_pack_id)
        artifacts.check_document(ctx, snapshot.source_artifact_id)
        for proposal_id in result["proposal_ids"]:
            knowledge.read_proposal(ctx, proposal_id)
    return s.DriftAnalysisView(
        analysis_id=job["job_id"],
        state=job["state"],
        findings=result.get("findings", []),
        proposal_ids=result.get("proposal_ids", []),
        usage=result.get("usage"),
        analyzed_commit_sha=result.get("analyzed_commit_sha"),
        pack_id=result.get("pack_id"),
    )


def _criteria(items):
    return [
        {
            "node_id": item.node_id,
            "revision": item.locked_revision,
            "criterion_id": criterion.criterion_id,
            "description": criterion.description,
        }
        for item in items
        if item.binding
        for criterion in item.content.acceptance_criteria
    ]


def _criterion_key(item):
    return item["node_id"], item["revision"], item["criterion_id"]


_HUNK = re.compile(r"@@ -(\d{1,8})(?:,(\d{1,8}))? \+(\d{1,8})(?:,(\d{1,8}))? @@(?: .*)?")


def _diff_head_lines(path, patch):
    """Index new-side lines by repository line number. Incomplete or multi-file patches provide no evidence."""
    lines = {}
    old_left = new_left = 0
    in_hunk = False
    next_line = 0
    for record in patch.splitlines():
        hunk = _HUNK.fullmatch(record)
        if hunk:
            old_size, new_start, new_size = int(hunk[2] or 1), int(hunk[3]), int(hunk[4] or 1)
            if old_left or new_left or new_start < next_line or (new_size and new_start == 0):
                return {}
            old_left, new_left, next_line, in_hunk = old_size, new_size, new_start, True
        elif not in_hunk:
            if record.startswith("+++ ") and record[4:] not in (path, "b/" + path):
                return {}
            if record.startswith("@@"):
                return {}
        elif record == r"\ No newline at end of file":
            continue
        elif record and record[0] in " +-":
            if record[0] in " -":
                old_left -= 1
            if record[0] in " +":
                lines[str(next_line)] = record[1:]
                next_line += 1
                new_left -= 1
            if old_left < 0 or new_left < 0:
                return {}
        else:
            return {}
    return lines if not (old_left or new_left) else {}


def _evidence(ctx, snapshot):
    files = snapshot.modified_files
    provenance = "INLINE_SNAPSHOT"
    if snapshot.source_artifact_id:
        provenance = "REGISTERED_SOURCE"
        source = artifacts.sanitized_text(
            ctx,
            snapshot.source_artifact_id,
            repository_id=snapshot.repository_id,
            commit_sha=snapshot.head_commit_sha,
        )
        matched = [
            f
            for f in files
            if source == (f.content_at_commit if f.content_at_commit is not None else f.git_diff)
        ]
        if len(matched) > 1:
            return {}
        if matched:
            files = matched
        elif (
            not source.strip()
            or files
            and all(f.change_type == "DELETED" for f in files)
            or source.startswith(("diff --git ", "--- ", "@@ "))
        ):
            return {}
        else:
            return {
                f"artifact/{snapshot.source_artifact_id}": {
                    "text": source,
                    "redacted": MASK in source,
                    "kind": "artifact",
                    "provenance": provenance,
                }
            }
    documents = {}
    for file in files:
        if file.change_type == "DELETED":
            continue
        meta = {"change_type": file.change_type, "provenance": provenance, "redacted": file.content_redacted}
        if file.content_at_commit is not None:
            text = file.content_at_commit
            if text.strip():
                documents[file.file_path] = meta | {
                    "kind": "file",
                    "text": text,
                    "redacted": meta["redacted"] or MASK in text,
                }
        elif file.git_diff:
            lines = _diff_head_lines(file.file_path, file.git_diff)
            if any(line.strip() for line in lines.values()):
                documents[file.file_path] = meta | {
                    "kind": "diff",
                    "head_lines": lines,
                    "redacted": meta["redacted"] or any(MASK in value for value in lines.values()),
                }
    return documents


def _cited_file(location, documents):
    path, _, lines = location.partition(":")
    doc = documents.get(path)
    if not doc or doc["redacted"]:
        return None
    if location == path:
        return path if doc["kind"] != "diff" else None
    match = re.fullmatch(r"([1-9][0-9]{0,7})(?:-([1-9][0-9]{0,7}))?", lines)
    if not match:
        return None
    start, end = int(match[1]), int(match[2] or match[1])
    if doc["kind"] == "diff":
        head = doc["head_lines"]
        if 0 < end - start + 1 <= len(head) and all(str(n) in head for n in range(start, end + 1)):
            return path
    elif 1 <= start <= end <= len(doc["text"].splitlines()):
        return path
    return None


def _ground_findings(criteria, documents, output):
    by_key = {}
    known = {_criterion_key(item) for item in criteria}
    for finding in output.findings:
        key = (finding.node_id, finding.revision, finding.criterion_id)
        if key not in known or key in by_key:
            raise _invalid("Model result references a duplicate or unknown criterion")
        by_key[key] = finding
    results = []
    for criterion in criteria:
        key = _criterion_key(criterion)
        item = by_key.get(key)
        if (
            not item
            or item.category == "INSUFFICIENT_EVIDENCE"
            or not item.explanation.strip()
            or MASK in criterion["description"]
            or not item.evidence_locations
            or not all(_cited_file(loc, documents) for loc in item.evidence_locations)
        ):
            results.append(
                s.DriftFinding(
                    node_id=key[0],
                    revision=key[1],
                    category="INSUFFICIENT_EVIDENCE",
                    explanation=f"{key[2]}: Insufficient unmasked evidence in this snapshot.",
                    evidence_locations=[],
                    confidence=0,
                )
            )
        else:
            data = item.model_dump(exclude={"criterion_id"})
            results.append(s.DriftFinding(**(data | {"explanation": f"{key[2]}: {item.explanation}"})))
    return results


def _propose_gaps(ctx, job_id, pack, snapshot, criteria, findings):
    gaps = defaultdict(list)
    for criterion, item in zip(criteria, findings, strict=True):
        if item.category == "SPEC_GAP":
            gaps[(item.node_id, item.revision)].append(criterion["criterion_id"])
    if not gaps:
        return []
    sources = {pack.task_node_id, *(item.node_id for item in pack.locked_items if item.binding)}
    source_roles = ["DEVELOPER"]
    if snapshot.source_artifact_id:
        ids, roles = knowledge._artifact_sources(ctx, snapshot.source_artifact_id)
        sources.update(ids)
        source_roles.extend(roles)
    proposals = []
    for (node_id, revision), criterion_ids in sorted(gaps.items()):
        # Use the complete immutable revision. A display/pack projection can omit private links or mask text.
        row = ctx.db.execute(
            """SELECT r.content, n.current_revision FROM core.node_revisions r
            JOIN core.node_visibility n USING(pool_id,node_id)
            WHERE r.pool_id=%s AND r.node_id=%s AND r.revision_number=%s""",
            (ctx.pool_id, node_id, revision),
        ).fetchone()
        if row[1] != revision:
            continue  # Historical analysis remains valid; a newer specification requires a fresh proposal.
        content = s.KnowledgeContent.model_validate(row[0])
        # Published revisions can outlive the current artifact ACL. Resolve evidence via the scoped analysis.
        reason = f"Drift analysis {job_id} reported a specification gap for {', '.join(criterion_ids)}."
        content.content_markdown += "\n\n" + reason
        request = s.ChangeProposalRequest(
            target_node_id=node_id,
            base_revision=revision,
            proposed_content=content,
            source_node_ids=sorted(sources),
            min_role=knowledge._maximum_role(source_roles),
            change_reason=reason,
        )
        proposals.append(str(knowledge.propose(ctx, request, operator_job_id=job_id).proposal_id))
    return proposals


def process_drift(ctx, job):
    data = job["payload"]
    snapshot = s.CodeSnapshotPayload.model_validate(data["code_snapshot"])
    pack = _check_snapshot(ctx, data["task_node_id"], snapshot)
    criteria = _criteria(pack.locked_items)
    documents = _evidence(ctx, snapshot)
    config = _config(ctx, data["config_revision"])
    usage = None
    output = DriftOutput(findings=[])
    if criteria and any(not doc["redacted"] for doc in documents.values()):
        prompt = {
            "task": "Return one finding per supplied criterion, based only on the snapshot. "
            "Use path or path:line-range evidence locations. Diffs require exact head_lines ranges. "
            "Missing and masked evidence is insufficient.",
            "output_schema": DriftOutput.model_json_schema(),
            "criteria": criteria,
            "files": documents,
            "coverage": snapshot.coverage,
            "commit": snapshot.head_commit_sha,
            "pack_id": str(pack.pack_id),
        }
        result, counts = _generate(ctx, config, prompt)
        output = DriftOutput.model_validate(result)
        usage = s.ModelUsage(
            provider_model=config["generation_model"], prompt_version=config["prompt_version"], **counts
        ).model_dump()
    findings = _ground_findings(criteria, documents, output)
    proposal_ids = _propose_gaps(ctx, job["job_id"], pack, snapshot, criteria, findings)
    return {
        "findings": [f.model_dump() for f in findings],
        "proposal_ids": proposal_ids,
        "usage": usage,
        "pack_id": str(pack.pack_id),
        "analyzed_commit_sha": snapshot.head_commit_sha,
        "analyzed_files": [
            p for p, doc in documents.items() if doc["kind"] == "file" and not doc["redacted"]
        ],
    }


def graph_evidence(ctx):
    rows = ctx.db.execute(
        """SELECT job_id FROM core.derived_jobs WHERE pool_id=%s AND requested_by=%s
                          AND kind='DRIFT' AND state='READY' ORDER BY created_at DESC, job_id DESC""",
        (ctx.pool_id, ctx.actor),
    ).fetchall()
    for (job_id,) in rows:
        job = jobs.get(ctx, job_id)
        try:
            authorize_job(ctx, job)
        except DomainError as exc:
            if exc.status not in (403, 404):
                raise
            continue
        snapshot = s.CodeSnapshotPayload.model_validate(job["payload"]["code_snapshot"])
        allowed = set(job["result"]["analyzed_files"])
        snapshot.modified_files = [f for f in snapshot.modified_files if f.file_path in allowed]
        yield (
            job["payload"]["task_node_id"],
            snapshot,
            [s.DriftFinding.model_validate(f) for f in job["result"]["findings"]],
        )


def _review_sources(ctx, review_id, verification_id):
    review = reviews._row(ctx, review_id)
    original = runs.stamp_by_id(ctx, review["verification_id"])
    stamp = (
        original
        if str(original.verification_id) == str(verification_id)
        else runs.stamp_by_id(ctx, verification_id)
    )
    if stamp.verification_id != original.verification_id:
        run = runs.read_run(ctx, stamp.run_id)
        if (
            run.request.revalidate_review_id != review["review_id"]
            or stamp.task_node_id != original.task_node_id
        ):
            raise missing()
    binding = runs.candidate_binding(ctx, stamp.run_id)
    sources = {binding.candidate_artifact_id: ("CANDIDATE", stamp.candidate_commit_sha)}
    original_evidence = {(check.check_id, check.evidence_artifact_id) for check in original.checks}
    for check in stamp.checks:
        reused = (check.check_id, check.evidence_artifact_id) in original_evidence
        sources[check.evidence_artifact_id] = (
            "EVIDENCE",
            original.candidate_commit_sha if reused else stamp.candidate_commit_sha,
        )
    for identifier, (kind, commit) in sources.items():
        _, actual_kind, _, repo, sha = artifacts.source(ctx, identifier)
        if (actual_kind, repo, sha) != (kind, stamp.repository_id, commit):
            raise missing()
        artifacts.check_document(ctx, identifier, importing=True)
    return stamp, binding, sources


def authorize_job(ctx, job):
    data = job["payload"]
    if job["kind"] == "DRIFT":
        if ctx.actor != job["requested_by"]:
            raise missing()
        _check_snapshot(
            ctx, data["task_node_id"], s.CodeSnapshotPayload.model_validate(data["code_snapshot"])
        )
        # Generated proposals inherit the most restrictive source. Protect cached results on scope changes.
        for proposal_id in (job["result"] or {}).get("proposal_ids", []):
            knowledge.read_proposal(ctx, proposal_id)
    elif job["kind"] == "REVIEW_EXPLANATION":
        _review_sources(ctx, data["review_id"], data["verification_id"])
    else:
        raise missing()


def authorize_drift_retry(ctx, job):
    # The worker will run under the original delegation even when a different administrator retries it.
    requester = ctx.as_user(
        job["requested_by"], minimum="DEVELOPER", expected_revision=job["membership_revision"]
    )
    authorize_job(requester, job)
    if ctx.actor != requester.actor:
        data = job["payload"]
        snapshot = s.CodeSnapshotPayload.model_validate(data["code_snapshot"])
        packs.task_requirements(ctx, data["task_node_id"])
        packs._visible_items(ctx, snapshot.context_pack_id)
        if snapshot.source_artifact_id:
            artifacts.check_document(ctx, snapshot.source_artifact_id, importing=True)


def request_explanation(ctx, review_id, body):
    stamp, _, _ = _review_sources(ctx, review_id, body.verification_id)
    if not re.fullmatch(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8}){0,3}", body.locale):
        raise _invalid("A language tag is required")
    data = {
        "review_id": str(review_id),
        "verification_id": str(body.verification_id),
        "locale": body.locale.lower(),
        "config_revision": _config(ctx)["revision"],
    }
    fingerprint = s.canonical_hash(data)
    # The review audience shares one generation; stale requester delegations cannot strand a new request.
    existing = ctx.db.execute(
        """
        SELECT j.job_id FROM core.derived_jobs j JOIN core.actor_snapshots a
          ON (a.pool_id,a.user_id)=(j.pool_id,j.requested_by)
        WHERE j.pool_id=%s AND j.kind='REVIEW_EXPLANATION' AND j.input_fingerprint=%s
          AND (j.state='READY' OR (a.is_active AND a.membership_revision=j.membership_revision))
        ORDER BY (j.state='READY') DESC, j.created_at DESC LIMIT 1
    """,
        (ctx.pool_id, fingerprint),
    ).fetchone()
    if existing:
        return read_explanation(ctx, existing[0])
    job_id = jobs.enqueue(ctx, "REVIEW_EXPLANATION", data, fingerprint=fingerprint)
    # The pool mutation lock serializes version assignment across locales and requesters.
    ctx.db.execute(
        """
        INSERT INTO core.review_explanation_requests(explanation_id,pool_id,task_node_id,review_id,
                                                      verification_id,generation_version,locale)
        SELECT %s,%s,%s,%s,%s,COALESCE(MAX(generation_version),0)+1,%s
        FROM core.review_explanation_requests WHERE review_id=%s
        ON CONFLICT(explanation_id) DO NOTHING
    """,
        (job_id, ctx.pool_id, stamp.task_node_id, review_id, body.verification_id, data["locale"], review_id),
    )
    return read_explanation(ctx, job_id)


def _explanation(ctx, job):
    row = ctx.db.execute(
        """
        SELECT r.review_id,r.verification_id,r.generation_version,e.content,e.provider_model,e.prompt_version
        FROM core.review_explanation_requests r LEFT JOIN core.review_explanations e USING(explanation_id)
        WHERE r.pool_id=%s AND r.explanation_id=%s""",
        (ctx.pool_id, job["job_id"]),
    ).fetchone()
    if not row:
        raise missing()
    review_id, verification_id, version, content, model, prompt = row
    return s.ReviewExplanationView(
        explanation_id=job["job_id"],
        review_id=review_id,
        verification_id=verification_id,
        generation_version=version,
        created_at=job["created_at"],
        provider_model=model,
        prompt_version=prompt,
        state="QUEUED" if job["state"] == "RUNNING" else job["state"],
        **(content or {}),
    )


def read_explanation(ctx, explanation_id):
    job = jobs.get(ctx, explanation_id)
    if job["kind"] != "REVIEW_EXPLANATION":
        raise missing()
    authorize_job(ctx, job)
    return _explanation(ctx, job)


def latest_explanation(ctx, review_id, verification_id):
    rows = ctx.db.execute(
        """
        SELECT explanation_id FROM (
            SELECT DISTINCT ON (verification_id) explanation_id, verification_id, generation_version
            FROM core.review_explanation_requests WHERE pool_id=%s AND review_id=%s
            ORDER BY verification_id, generation_version DESC
        ) newest ORDER BY (verification_id=%s) DESC, generation_version DESC
    """,
        (ctx.pool_id, review_id, verification_id),
    ).fetchall()
    for (explanation_id,) in rows:
        try:
            return read_explanation(ctx, explanation_id)
        except DomainError as exc:
            if exc.status not in (403, 404):
                raise
    return None


_PARTICIPANT = r"[A-Za-z][A-Za-z0-9_]{0,39}"
_LABEL = r"[\w ,.?()/-]{1,160}"
_DECLARATION = re.compile(rf"(?:participant|actor) {_PARTICIPANT}(?: as {_LABEL})?")
_MESSAGE = re.compile(rf"{_PARTICIPANT}(?:->>|-->>|->|-->){_PARTICIPANT}: *{_LABEL}")


def _check_story(story, criteria, evidence):
    if re.search(r"[<>\x00-\x08\x0b\x0c\x0e-\x1f]", story.story_summary) or not story.story_summary.strip():
        raise _invalid("Invalid review summary")
    # Each complete line has one grammatical role. No directives, HTML, escapes, links or comments.
    diagram = story.visual_sequence_mermaid
    if re.search(r"[^\S \n]", diagram):
        raise _invalid("Unsupported sequence diagram whitespace")
    lines = [line.strip(" ") for line in diagram.split("\n") if line.strip(" ")]
    if (
        not lines
        or lines[0] != "sequenceDiagram"
        or len(lines) > 100
        or not any(_MESSAGE.fullmatch(line) for line in lines[1:])
        or not all(_DECLARATION.fullmatch(line) or _MESSAGE.fullmatch(line) for line in lines[1:])
    ):
        raise _invalid("Unsupported sequence diagram syntax")
    remaining = {_criterion_key(item) for item in criteria}
    for item in story.checklist:
        key = (item.node_id, item.revision, item.criterion_id)
        if key not in remaining:
            raise _invalid("Unknown or duplicate explanation criterion")
        remaining.remove(key)
        if item.assessment == "UNVERIFIED" and item.evidence_artifact_id is None:
            continue
        if item.evidence_artifact_id not in evidence.get(key, set()):
            raise _invalid("Checklist evidence must belong to this criterion and verification")
    if remaining:
        raise _invalid("Explanation checklist must cover the binding criteria")


def _review_text(ctx, identifier):
    report = artifacts.scan(ctx, identifier)
    if report.state == "QUARANTINED":
        return {"available": False}
    copy = report.sanitized_artifact_id or identifier
    digest = artifacts.source(ctx, copy)[0]
    text = artifact_service.read_bytes(ctx, copy, digest).decode("utf-8")
    limit = 1800
    return {"text": text[:limit], "truncated": len(text) > limit, "redaction": report.state}


def process_explanation(ctx, job):
    data = job["payload"]
    stamp, binding, sources = _review_sources(ctx, data["review_id"], data["verification_id"])
    items, _ = packs._visible_items(ctx, stamp.context_pack_id)
    criteria = _criteria(items)
    revisions = {item.node_id: item.locked_revision for item in items if item.binding}
    checks = {check.check_id: check for check in stamp.checks}
    plan = verification.read_plan(ctx, stamp.plan_id)
    evidence = defaultdict(set)
    bound_checks = []
    for requirement in plan.definition.checks:
        check = checks[requirement.check_id]
        key = (requirement.node_id, revisions.get(requirement.node_id), requirement.criterion_id)
        if requirement.node_id:
            evidence[key].add(check.evidence_artifact_id)
        bound_checks.append(
            {
                "node_id": requirement.node_id,
                "criterion_id": requirement.criterion_id,
                "instruction": requirement.instruction,
                **check.model_dump(),
            }
        )
    prompt = {
        "task": "Write a review story in the requested locale. Describe the verified candidate and its limits. "
        "Use only a sequenceDiagram of plain participant declarations and message arrows. "
        "Give every criterion one checklist entry. Cite its own check evidence or mark UNVERIFIED.",
        "output_schema": Story.model_json_schema(),
        "locale": data["locale"],
        "criteria": criteria,
        "source_commit": stamp.source_commit_sha,
        "candidate_commit": stamp.candidate_commit_sha,
        "changed_paths": binding.changed_paths,
        "classification": binding.classification,
        "checks": bound_checks,
        "documents": [
            {"artifact_id": key, "kind": kind, **_review_text(ctx, key)} for key, (kind, _) in sources.items()
        ],
    }
    config = _config(ctx, data["config_revision"])
    result, _ = _generate(ctx, config, prompt)
    story = Story.model_validate(result)
    _check_story(story, criteria, evidence)
    ctx.db.execute(
        """
        INSERT INTO core.review_explanations(explanation_id,review_id,verification_id,generation_version,
                                             content,provider_model,prompt_version)
        SELECT explanation_id,review_id,verification_id,generation_version,%s,%s,%s
        FROM core.review_explanation_requests WHERE pool_id=%s AND explanation_id=%s
    """,
        (
            Jsonb(story.model_dump()),
            config["generation_model"],
            config["prompt_version"],
            ctx.pool_id,
            job["job_id"],
        ),
    )
    return {"explanation_id": str(job["job_id"])}
