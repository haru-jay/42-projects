"""Crewloom v4.1 core and integration contracts. Generate JSON Schema with generate_contracts.py.

Pool-scoped requests use URL pool_id. Responses may repeat it for identity.
Models validate shape/local invariants; authorization and DB checks are server duties.
"""
from __future__ import annotations

from datetime import date, timedelta
import hashlib
import json
from enum import Enum
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, StringConstraints, model_validator

Hash256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
GitOid = Annotated[str, Field(pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")]
Identifier = Annotated[str, Field(min_length=1, max_length=128)]
PositiveInt = Annotated[int, Field(ge=1)]
NonNegativeInt = Annotated[int, Field(ge=0)]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def canonical_hash(value) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class RoleEnum(str, Enum):
    OWNER = "OWNER"
    ADMIN = "ADMIN"
    REVIEWER = "REVIEWER"
    DEVELOPER = "DEVELOPER"
    GUEST = "GUEST"


class NodeTypeEnum(str, Enum):
    PRD = "PRD"
    REQ = "REQ"
    FEATURE = "FEATURE"
    CONTRACT = "CONTRACT"
    USERFLOW = "USERFLOW"
    ADR = "ADR"
    TASK = "TASK"
    CODE_ENTITY = "CODE_ENTITY"


class VerificationStateEnum(str, Enum):
    UNVERIFIED = "UNVERIFIED"
    VERIFIED = "VERIFIED"
    FAILED = "FAILED"
    OBSOLETE = "OBSOLETE"


class AutomationMode(str, Enum):
    AUTO = "AUTO"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    NOTIFY_ONLY = "NOTIFY_ONLY"


class AutomationPolicy(ContractModel):
    index_and_diagram_refresh: AutomationMode = AutomationMode.AUTO
    impact_analysis_display: AutomationMode = AutomationMode.AUTO
    ai_spec_proposal: AutomationMode = AutomationMode.APPROVAL_REQUIRED
    module_contract_change: AutomationMode = AutomationMode.APPROVAL_REQUIRED
    schedule_and_assignee_change: AutomationMode = AutomationMode.APPROVAL_REQUIRED
    task_creation: AutomationMode = AutomationMode.APPROVAL_REQUIRED


class InternalServiceHeaders(ContractModel):
    x_internal_service_key: str = Field(min_length=1, alias="X-Internal-Service-Key")
    x_request_id: Identifier = Field(alias="X-Request-Id")


class InternalCallerHeaders(InternalServiceHeaders):
    """Delegated human call. Service-only calls use InternalServiceHeaders."""
    x_actor_user_id: Identifier = Field(alias="X-Actor-User-Id")
    x_actor_role: RoleEnum = Field(alias="X-Actor-Role")
    x_actor_membership_revision: PositiveInt = Field(alias="X-Actor-Membership-Revision")


class ErrorCode(str, Enum):
    MEMBERSHIP_NOT_SYNCED = "MEMBERSHIP_NOT_SYNCED"
    ACTOR_CONTEXT_STALE = "ACTOR_CONTEXT_STALE"
    UNAUTHENTICATED = "UNAUTHENTICATED"
    FORBIDDEN = "FORBIDDEN"
    NOT_FOUND = "NOT_FOUND"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    POOL_ID_MISMATCH = "POOL_ID_MISMATCH"
    REQUIRED_CONTEXT_FORBIDDEN = "REQUIRED_CONTEXT_FORBIDDEN"
    IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
    REVISION_CONFLICT = "REVISION_CONFLICT"
    PLAN_NOT_READY = "PLAN_NOT_READY"
    MANIFEST_CHANGED = "MANIFEST_CHANGED"
    TARGET_MOVED = "TARGET_MOVED"
    REAPPROVAL_REQUIRED = "REAPPROVAL_REQUIRED"
    INTEGRATION_BUSY = "INTEGRATION_BUSY"
    RECOVERY_REQUIRED = "RECOVERY_REQUIRED"
    CAPABILITY_UNAVAILABLE = "CAPABILITY_UNAVAILABLE"
    RESULT_CONFLICT = "RESULT_CONFLICT"
    CURSOR_EXPIRED = "CURSOR_EXPIRED"
    SECRET_REVIEW_REQUIRED = "SECRET_REVIEW_REQUIRED"
    POOL_DELETING = "POOL_DELETING"
    RATE_LIMITED = "RATE_LIMITED"
    TEMPORARY_UNAVAILABLE = "TEMPORARY_UNAVAILABLE"
    STAMP_UNAVAILABLE = "STAMP_UNAVAILABLE"
    RESERVATION_DEADLINE_EXCEEDED = "RESERVATION_DEADLINE_EXCEEDED"
    ENVIRONMENT_DIGEST_MISMATCH = "ENVIRONMENT_DIGEST_MISMATCH"
    PROBE_HEAD_MISMATCH = "PROBE_HEAD_MISMATCH"


class ErrorResponse(ContractModel):
    error_code: ErrorCode
    message: str
    retryable: bool = False
    details: dict[str, Any] | None = None

    @model_validator(mode="after")
    def validate_known_details(self):
        if self.error_code == ErrorCode.STAMP_UNAVAILABLE:
            if self.details and "failure_reason" in self.details:
                PreStartStampDetails.model_validate(self.details)
            else:
                StampUnavailableDetails.model_validate(self.details)
        return self


class ActorSnapshot(ContractModel):
    user_id: Identifier
    display_name: str = Field(min_length=1)
    role: RoleEnum
    domain_label: str | None = None
    is_active: bool = True


class CreatePoolRequest(ContractModel):
    org_id: Identifier
    project_id: Identifier
    project_name: str = Field(min_length=1)
    initial_members: list[ActorSnapshot] = Field(default_factory=list)
    org_policy_snapshot: OrgPolicySnapshot | None = None


class CreatePoolResponse(ContractModel):
    pool_id: UUID
    pool_revision: PositiveInt
    automation_policy: AutomationPolicy


class ActorSyncRequest(ContractModel):
    membership_revision: PositiveInt
    actor: ActorSnapshot


class ActorSyncResponse(ContractModel):
    actor: ActorSnapshot
    requested_revision: PositiveInt
    stored_revision: PositiveInt
    applied: bool


class NodeRevisionRef(ContractModel):
    node_id: Identifier
    revision: PositiveInt


class FlowBranch(ContractModel):
    condition: str
    target_uf_node_id: Identifier
    action: str | None = None
    contract_node_id: Identifier | None = None


class FlowTransitions(ContractModel):
    """Canonical outgoing transitions; incoming edges are a projection."""
    next_branches: list[FlowBranch] = Field(default_factory=list)


class AcceptanceCriterion(ContractModel):
    criterion_id: Identifier
    description: str = Field(min_length=1)


class SemanticRelation(ContractModel):
    target_node_id: Identifier
    relation_type: Literal["SPLITS_INTO", "REQUIRES_CONTRACT", "IMPLEMENTS", "TARGETS", "GOVERNS"]


class KnowledgeContent(ContractModel):
    title: str = Field(min_length=1)
    content_markdown: str
    contract_schema: dict[str, Any] | None = None
    flow_transitions: FlowTransitions | None = None
    acceptance_criteria: list[AcceptanceCriterion] = Field(default_factory=list)
    relations: list[SemanticRelation] = Field(default_factory=list)


class NodeCreateRequest(ContractModel):
    node_id: Identifier
    node_type: NodeTypeEnum
    min_role: RoleEnum = RoleEnum.GUEST
    content: KnowledgeContent
    change_reason: str = Field(min_length=1)


class KnowledgeNodeView(ContractModel):
    node_id: Identifier
    node_type: NodeTypeEnum
    revision: PositiveInt
    min_role: RoleEnum
    content: KnowledgeContent
    archived: bool = False
    shared_source: SharedSourceProvenance | None = None


class ChangeProposalRequest(ContractModel):
    operation: Literal["CREATE_NODE", "UPDATE_NODE"] = "UPDATE_NODE"
    target_node_id: Identifier
    base_revision: NonNegativeInt
    min_role: RoleEnum = RoleEnum.GUEST
    source_node_ids: list[Identifier] = Field(default_factory=list)
    node_type: NodeTypeEnum | None = None
    proposed_content: KnowledgeContent
    change_reason: str = Field(min_length=1)

    @model_validator(mode="after")
    def valid_operation(self):
        if self.operation == "CREATE_NODE" and (self.base_revision != 0 or self.node_type is None):
            raise ValueError("CREATE_NODE requires base_revision=0 and node_type")
        if self.operation == "UPDATE_NODE" and self.base_revision < 1:
            raise ValueError("UPDATE_NODE requires an existing revision")
        return self


class ProposalResponse(ContractModel):
    proposal_id: UUID
    min_role: RoleEnum
    source_node_ids: list[Identifier] = Field(default_factory=list)
    operation: Literal["CREATE_NODE", "UPDATE_NODE"]
    status: Literal["PENDING", "WAITING_INTEGRATION", "APPROVED", "REJECTED", "CONFLICT", "NOTIFIED"]
    target_node_id: Identifier
    base_revision: NonNegativeInt
    resulting_revision: PositiveInt | None = None
    proposer_id: Identifier
    created_at: AwareDatetime
    resolved_by: Identifier | None = None
    resolved_at: AwareDatetime | None = None
    effective_policy_revision: PositiveInt
    effective_policy_mode: AutomationMode
    node_type: NodeTypeEnum
    proposed_content: KnowledgeContent
    change_reason: str


class ProposalDecisionRequest(ContractModel):
    decision: Literal["APPROVE", "REJECT"]
    expected_current_revision: NonNegativeInt
    review_comment: str | None = None


class NodeArchiveRequest(ContractModel):
    expected_current_revision: PositiveInt
    reason: str = Field(min_length=1)


class NodeAccessUpdateRequest(ContractModel):
    expected_min_role: RoleEnum
    min_role: RoleEnum


class RequiredCheck(ContractModel):
    check_id: Identifier
    evidence_kind: Literal["AUTOMATED", "MANUAL"]
    scope: Literal["SOURCE_CHANGE", "CANDIDATE"] = "CANDIDATE"
    node_id: Identifier | None = None
    criterion_id: Identifier | None = None
    suite_version_id: UUID | None = None
    instruction: str = Field(min_length=1)

    @model_validator(mode="after")
    def coherent_evidence(self):
        if (self.node_id is None) != (self.criterion_id is None):
            raise ValueError("node_id and criterion_id must be provided together")
        if self.evidence_kind == "AUTOMATED" and self.suite_version_id is None:
            raise ValueError("Automated checks require a registered suite version")
        if self.evidence_kind == "MANUAL" and self.suite_version_id is not None:
            raise ValueError("Manual checks do not execute a suite")
        return self


class TaskRequirementsUpdateRequest(ContractModel):
    expected_requirements_revision: PositiveInt
    state: Literal["DRAFT", "APPROVED"]
    binding_node_ids: list[Identifier] = Field(default_factory=list)
    reason: str = Field(min_length=1)

    @model_validator(mode="after")
    def unique_roots(self):
        if len(set(self.binding_node_ids)) != len(self.binding_node_ids):
            raise ValueError("binding_node_ids must be unique")
        return self


class TaskRequirementsView(ContractModel):
    task_node_id: Identifier
    requirements_revision: PositiveInt
    state: Literal["DRAFT", "APPROVED"]
    binding_node_ids: list[Identifier]


class ContextPackCompileRequest(ContractModel):
    task_node_id: Identifier
    session_id: Identifier | None = None
    pack_purpose: Literal["DEVELOPMENT", "SUBMISSION", "ANALYSIS"] = "DEVELOPMENT"
    reference_node_ids: list[Identifier] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_development_session(self):
        if self.pack_purpose == "DEVELOPMENT" and self.session_id is None:
            raise ValueError("development packs require a session")
        return self


class ContextPackRefreshRequest(ContractModel):
    session_id: Identifier
    # Creates a NEW pack_id; old packs are retained.


class LockedKnowledgeItem(ContractModel):
    node_id: Identifier
    node_type: NodeTypeEnum
    locked_revision: PositiveInt
    binding: bool
    inclusion_reason: Literal["TASK_REQUIREMENT", "REFERENCE", "USERFLOW_NEIGHBOR", "RAG_QUERY"]
    content: KnowledgeContent


class ContextPackResponse(ContractModel):
    pack_id: UUID
    supersedes_pack_id: UUID | None = None
    pool_id: UUID
    task_node_id: Identifier
    session_id: Identifier | None = None
    pack_purpose: Literal["DEVELOPMENT", "SUBMISSION", "ANALYSIS"] = "DEVELOPMENT"
    requirements_revision: PositiveInt
    requirements_state: Literal["DRAFT", "APPROVED"]
    binding_manifest_hash: Hash256
    content_hash: Hash256
    locked_items: list[LockedKnowledgeItem]
    compiled_at: AwareDatetime
    # A development pack requires neither a test suite nor an approved verification plan.

    @model_validator(mode="after")
    def check_development_session(self):
        if self.pack_purpose == "DEVELOPMENT" and self.session_id is None:
            raise ValueError("development packs require a session")
        return self


class ContextStatusView(ContractModel):
    """Read-time projection, separate from immutable pack content."""
    pack_id: UUID
    evaluated_at_pool_revision: PositiveInt
    binding_current: bool
    reference_changes: list[NodeRevisionRef] = Field(default_factory=list)
    blocking_reasons: list[str] = Field(default_factory=list)


class ModifiedFileSnapshot(ContractModel):
    file_path: str = Field(min_length=1)
    change_type: Literal["ADDED", "MODIFIED", "DELETED", "RENAMED"]
    old_path: str | None = None
    git_diff: str | None = None
    content_at_commit: str | None = None
    content_redacted: bool = False
    redaction_report_id: UUID | None = None


class ExtractedAstEdge(ContractModel):
    source_symbol: str
    target_symbol: str
    relation_type: Literal["CALLS_AST", "IMPORTS_AST", "DEFINES_STRUCT"]
    file_path: str
    line_start: PositiveInt
    line_end: PositiveInt


class CodeSnapshotPayload(ContractModel):
    repository_id: Identifier
    start_commit_status: Literal["OBSERVED", "UNKNOWN"] = "OBSERVED"
    base_commit_sha: GitOid | None
    head_commit_sha: GitOid
    context_pack_id: UUID
    modified_files: list[ModifiedFileSnapshot] = Field(default_factory=list)
    extracted_ast_edges: list[ExtractedAstEdge] = Field(default_factory=list)
    coverage: Literal["CHANGED_FILES", "FULL_SNAPSHOT"] = "CHANGED_FILES"
    source_artifact_id: Identifier | None = None

    @model_validator(mode="after")
    def coherent_start_commit(self):
        if (self.start_commit_status == "OBSERVED") != (self.base_commit_sha is not None):
            raise ValueError("OBSERVED requires a SHA and UNKNOWN requires null")
        return self


class AgentActivityEvent(ContractModel):
    """Observations may propose changes; they cannot issue verification."""
    event_id: Identifier
    producer_id: Identifier
    sequence_no: PositiveInt
    task_node_id: Identifier
    session_id: Identifier
    checkpoint_type: Literal["TURN_COMPLETED_WITH_DIFF", "MCP_REPORT", "READY_FOR_REVIEW_REQUESTED"]
    code_snapshot: CodeSnapshotPayload
    reported_summary: str | None = None
    timestamp: AwareDatetime
    correction_of_request_key: Identifier | None = None
    observed_turn_id: Identifier | None = None
    started_turn_id: Identifier | None = None
    started_pack_id: UUID | None = None
    provenance_status: Literal["OBSERVED", "UNCONFIRMED"] = "UNCONFIRMED"

    @model_validator(mode="after")
    def check_execution_provenance(self):
        linked = self.started_turn_id is not None or self.started_pack_id is not None
        if linked != (self.provenance_status == "OBSERVED"):
            raise ValueError("execution provenance requires confirmed evidence")
        return self


class EventQueuedResponse(ContractModel):
    job_id: UUID
    event_id: Identifier
    status: Literal["QUEUED", "DUPLICATE"]
    queued_at: AwareDatetime
    accepted_pack_id: UUID | None = None  # First intake; unchanged on replay.


class VerificationRunRequest(ContractModel):
    task_node_id: Identifier
    context_pack_id: UUID
    plan_id: UUID
    repository_id: Identifier
    review_base_commit_sha: GitOid
    source_commit_sha: GitOid
    target_branch: Identifier
    expected_target_head_sha: GitOid
    revalidate_review_id: UUID | None = None


class VerificationRunView(ContractModel):
    run_id: UUID
    request: VerificationRunRequest
    requested_by: Identifier
    binding_manifest_hash: Hash256
    plan_hash: Hash256
    status: Literal["QUEUED", "RUNNING", "WAITING_EVIDENCE", "COMPLETED", "FAILED", "CANCELLED"]
    failure_reason: Literal["PRE_START_FAILURE"] | None = None
    source_commit_sha: GitOid
    expected_target_head_sha: GitOid
    candidate_commit_sha: GitOid | None = None
    candidate_artifact_id: Identifier | None = None
    change_scope_hash: Hash256
    evidence_scope_hashes: dict[str, Hash256] = Field(default_factory=dict)
    reuse_assessment: ReviewReuseAssessment | None = None

    @model_validator(mode="after")
    def matching_request(self):
        if self.failure_reason is not None and self.status != "FAILED":
            raise ValueError("pre-start failure requires a failed run")
        if (self.source_commit_sha != self.request.source_commit_sha
                or self.expected_target_head_sha != self.request.expected_target_head_sha):
            raise ValueError("run identity must match its immutable request")
        return self


class RunnerAssignmentRequest(ContractModel):
    runner_principal: Identifier


class RunnerAssignmentView(ContractModel):
    run_id: UUID
    runner_principal: Identifier
    assigned_at: AwareDatetime


class VerificationRunCancelRequest(ContractModel):
    reason: str = Field(min_length=1)


class CandidateBindingRequest(ContractModel):
    candidate_commit_sha: GitOid
    candidate_artifact_id: Identifier
    classification: Literal["CODE", "DOCUMENTATION"]
    changed_paths: list[str]
    target_changed_paths: list[str]
    conflict_resolved: bool
    classification_evidence_id: Identifier
    impact_evidence: CandidateImpactEvidence | None = None

    @model_validator(mode="after")
    def check_impact_binding(self):
        evidence = self.impact_evidence
        if evidence is not None and (
            evidence.candidate_commit_sha != self.candidate_commit_sha
            or evidence.conflict_resolved != self.conflict_resolved
            or set(evidence.changed_paths) != set(self.changed_paths)
            or set(evidence.target_changed_paths) != set(self.target_changed_paths)
        ):
            raise ValueError("impact evidence does not describe this binding")
        return self


class CheckResult(ContractModel):
    check_id: Identifier
    outcome: Literal["PASSED", "FAILED", "SKIPPED", "ERROR"]
    evidence_artifact_id: Identifier
    evidence_kind: Literal["AUTOMATED", "MANUAL"] = "AUTOMATED"


class PreStartFailureResult(ContractModel):
    """Terminal report by the assigned controller before any check started."""
    run_id: UUID
    candidate_commit_sha: GitOid
    executed: Literal[False]
    failure_reason: Literal["PRE_START_FAILURE"]
    completed_at: AwareDatetime


class TrustedVerificationResult(ContractModel):
    """Runner-only automated results. Manual evidence has its own endpoint."""
    run_id: UUID
    candidate_commit_sha: GitOid
    context_pack_id: UUID
    binding_manifest_hash: Hash256
    plan_hash: Hash256
    executed: bool
    clean_checkout: bool
    exit_code: int
    checks: list[CheckResult] = Field(min_length=1)
    log_artifact_id: Identifier
    completed_at: AwareDatetime
    check_environment_records: list[CheckEnvironmentRecord] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_checks(self):
        if len({c.check_id for c in self.checks}) != len(self.checks):
            raise ValueError("check_id must be unique")
        if any(check.evidence_kind != "AUTOMATED" for check in self.checks):
            raise ValueError("manual evidence is submitted separately")
        if self.check_environment_records:
            ids = [record.check_id for record in self.check_environment_records]
            if len(set(ids)) != len(ids) or set(ids) != {check.check_id for check in self.checks}:
                raise ValueError("reported environments must match executed checks")
        return self


class LegacyVerificationStamp(ContractModel):
    """Immutable pre-environment-record stamp, readable in historical reviews."""
    verification_id: UUID
    run_id: UUID
    task_node_id: Identifier
    context_pack_id: UUID
    binding_manifest_hash: Hash256
    plan_id: UUID
    plan_hash: Hash256
    change_scope_hash: Hash256
    repository_id: Identifier
    source_commit_sha: GitOid
    target_branch: Identifier
    expected_target_head_sha: GitOid
    candidate_commit_sha: GitOid
    checks: list[CheckResult]
    evidence_kinds: list[Literal["AUTOMATED", "MANUAL"]]
    verified_at: AwareDatetime


class VerificationStamp(LegacyVerificationStamp):
    check_environment_records: list[CheckEnvironmentRecord]

    @model_validator(mode="after")
    def match_automated_checks(self):
        if len({check.check_id for check in self.checks}) != len(self.checks):
            raise ValueError("duplicate stamp check")
        if {check.evidence_kind for check in self.checks} != set(self.evidence_kinds):
            raise ValueError("stamp evidence kinds must match its checks")
        check_ids = {c.check_id for c in self.checks if c.evidence_kind == "AUTOMATED"}
        records = [record.check_id for record in self.check_environment_records]
        if len(records) != len(set(records)) or set(records) != check_ids:
            raise ValueError("each automated check requires exactly one environment record")
        return self


class ReviewCreateRequest(ContractModel):
    task_node_id: Identifier
    verification_id: UUID


class ReviewDecisionRequest(ContractModel):
    decision: Literal["APPROVE", "REQUEST_CHANGES", "REVOKE"]
    comment: str | None = None


class SpecComplianceItem(ContractModel):
    node_id: Identifier
    revision: PositiveInt
    criterion_id: Identifier
    assessment: Literal["MATCHED", "VIOLATED", "UNVERIFIED"]
    evidence_artifact_id: Identifier | None = None


class ReviewPackageView(ContractModel):
    review_id: UUID
    source_author_user_ids: list[Identifier] = Field(
        min_length=1, description="최초 리뷰 대상 검증 실행의 전체 변경 작성자 ID"
    )
    pool_id: UUID
    task_node_id: Identifier
    review_round: PositiveInt
    change_scope_hash: Hash256
    original_verification_stamp: VerificationStamp | LegacyVerificationStamp
    latest_candidate_stamp: VerificationStamp | LegacyVerificationStamp | None = None
    decision: Literal["PENDING", "APPROVED", "CHANGES_REQUESTED", "REVOKED"]
    decisions: list[ReviewDecisionView]
    comments: list[ReviewCommentView] = Field(default_factory=list)
    approval_valid: bool
    integration_ready: bool
    invalidation_reasons: list[str]
    explanation: ReviewExplanationView | None = None


class MergePrepareRequest(ContractModel):
    review_id: UUID
    verification_id: UUID
    expected_target_head_sha: GitOid


class MergeOperationView(ContractModel):
    operation_id: UUID
    review_id: UUID
    verification_id: UUID
    repository_id: Identifier
    target_branch: Identifier
    expected_target_head_sha: GitOid
    candidate_commit_sha: GitOid
    fence_token: PositiveInt
    state: Literal["PREPARED", "EXECUTING", "CANCEL_REQUESTED", "RECONCILING", "COMMITTED", "ABORTED"]
    reservation_deadline: AwareDatetime
    blocked_node_ids: list[Identifier]
    recovery_request_id: UUID | None = None


class MergeFinalizeRequest(ContractModel):
    """Integration-service-only; authenticated receipt bound to the operation."""
    fence_token: PositiveInt
    result: Literal["COMMITTED", "ABORTED"]
    observed_target_head_sha: GitOid
    executor_receipt_id: Identifier
    receipt: ConnectorWriteReceipt

    @model_validator(mode="after")
    def matching_receipt(self):
        expected_outcome = "APPLIED" if self.result == "COMMITTED" else "NOT_APPLIED"
        if (self.fence_token != self.receipt.fence_token
                or self.observed_target_head_sha != self.receipt.observed_target_head_sha
                or self.executor_receipt_id != self.receipt.connector_receipt_id
                or self.receipt.operation_outcome != expected_outcome
                or self.receipt.writer_state != "FENCED"):
            raise ValueError("finalize must match a finished writer receipt")
        return self


class NodeEventData(ContractModel):
    event_type: Literal["NODE_CHANGED", "PROPOSAL_CHANGED", "INDEX_CHANGED"]
    node_id: Identifier
    revision: PositiveInt | None = None
    proposal_id: UUID | None = None
    job_id: UUID | None = None


class TaskEventData(ContractModel):
    event_type: Literal["TASK_CHANGED", "REQUIREMENTS_CHANGED", "VERIFICATION_CHANGED", "REVIEW_CHANGED"]
    task_node_id: Identifier
    resource_id: UUID | None = None

    @model_validator(mode="after")
    def resource_required(self):
        if self.event_type in {"VERIFICATION_CHANGED", "REVIEW_CHANGED"} and self.resource_id is None:
            raise ValueError("verification/review changes require a retrievable resource_id")
        return self


class IntegrationEventData(ContractModel):
    event_type: Literal["MERGE_CHANGED", "RECOVERY_CHANGED"]
    operation_id: UUID
    state: str


class PoolEventData(ContractModel):
    event_type: Literal["POLICY_CHANGED", "MEMBERSHIP_CHANGED", "POOL_DELETION_CHANGED"]
    resource_id: Identifier
    revision: PositiveInt


EventData = Annotated[NodeEventData | TaskEventData | IntegrationEventData | PoolEventData, Field(discriminator="event_type")]


class OutboxEvent(ContractModel):
    event_id: UUID
    delivery_seq: PositiveInt
    pool_revision: PositiveInt
    data: EventData


class EventsPage(ContractModel):
    events: list[OutboxEvent]
    next_cursor: NonNegativeInt
    has_more: bool


class VisibleEventsQuery(ContractModel):
    cursor: str | None = None
    limit: int = Field(default=50, ge=1, le=200)


class VisibleEvent(ContractModel):
    notification_id: UUID
    topic: Literal["KNOWLEDGE", "TASKS", "REVIEWS", "INTEGRATION", "POLICY", "MEMBERSHIP", "POOL"]
    subject_id: Identifier | None = None
    signal_kind: Literal["RESOURCE_CHANGED", "ACCESS_REFRESH_REQUIRED"] = "RESOURCE_CHANGED"
    invalidate_cursors: bool = False

    @model_validator(mode="after")
    def validate_refresh(self):
        if self.signal_kind == "ACCESS_REFRESH_REQUIRED" and (
            self.subject_id is not None or not self.invalidate_cursors
        ):
            raise ValueError("access refresh requires anonymous list cursor invalidation")
        return self


class VisibleEventsPage(ContractModel):
    events: list[VisibleEvent]
    next_cursor: str
    has_more: bool


class SourceReference(ContractModel):
    node_id: Identifier
    node_type: NodeTypeEnum
    revision_number: PositiveInt
    title: str
    author_display_name: str
    change_reason: str
    relevance_score: float = Field(ge=0, le=1)


class RagQueryRequest(ContractModel):
    question: str = Field(min_length=1, max_length=8000)
    mode: Literal["CURRENT", "HISTORY"] = "CURRENT"
    context_pack_id: UUID | None = None


class RagAnswer(ContractModel):
    answer: str
    sources: list[SourceReference]
    status: Literal["GROUNDED", "NO_EVIDENCE", "CONFLICTING_SOURCES"]
    index_lagging: bool = False
    mini_graph: KnowledgeGraphView | None = None
    usage: ModelUsage


class LayoutPosition(ContractModel):
    x: float
    y: float


class CanvasLayoutPatch(ContractModel):
    expected_layout_revision: NonNegativeInt
    positions: dict[str, LayoutPosition]


class TaskBoardItem(ContractModel):
    task_node_id: Identifier
    title: str
    work_kind: Literal["CODE", "DOCUMENTATION"]
    assignees: list[ActorSnapshot]
    due_date: date | None = None
    milestone_id: UUID | None = None
    lifecycle: Literal["OPEN", "IN_PROGRESS", "DONE", "ARCHIVED"]
    context_status: Literal["MISSING", "CURRENT", "STALE", "ACCESS_BLOCKED"]
    requirements_state: Literal["DRAFT", "APPROVED"]
    plan_status: Literal["MISSING", "DRAFT", "APPROVED", "RETIRED"]
    verification_state: VerificationStateEnum
    active_run_status: Literal["QUEUED", "RUNNING", "WAITING_EVIDENCE", "COMPLETED", "FAILED", "CANCELLED"] | None = None
    review_decision: Literal["NONE", "PENDING", "APPROVED", "CHANGES_REQUESTED", "REVOKED"]
    approval_valid: bool
    merge_eligible: bool
    verified_criteria: NonNegativeInt
    required_criteria: NonNegativeInt
    blocking_reasons: list[str]


class TaskBoardView(ContractModel):
    pool_id: UUID
    evaluated_at_pool_revision: PositiveInt
    tasks: list[TaskBoardItem]


class CanvasNodeView(ContractModel):
    node_id: Identifier
    title: str
    revision: PositiveInt
    position: LayoutPosition
    assignees: list[ActorSnapshot]
    tasks: list[TaskBoardItem]
    zoom_level_2: CanvasDrilldown


class GraphEdgeView(ContractModel):
    source_node_id: Identifier
    target_node_id: Identifier
    relation_type: str
    provenance: Literal["EXPLICIT", "EXTRACTED", "INFERRED"]
    confidence: float = Field(ge=0, le=1)


class UserFlowCanvasView(ContractModel):
    pool_id: UUID
    layout_revision: NonNegativeInt
    nodes: list[CanvasNodeView]
    edges: list[GraphEdgeView]


class UserFlowContextView(ContractModel):
    current: KnowledgeNodeView
    incoming: list[NodeRevisionRef]
    outgoing: FlowTransitions


class ImpactItem(ContractModel):
    node_id: Identifier
    node_type: NodeTypeEnum
    title: str
    revision: PositiveInt
    confidence: float = Field(ge=0, le=1)
    impact: Literal["BINDING_CHANGE", "REFERENCE_ONLY", "INFERRED"]
    task_node_ids: list[Identifier]
    assignees: list[ActorSnapshot]
    required_check_ids: list[Identifier]
    reason: str


class DominoImpactView(ContractModel):
    source_node_id: Identifier
    columns: list[ImpactColumn]
    policy: PolicyResolution

    @model_validator(mode="after")
    def all_stages(self):
        if [c.stage for c in self.columns] != [0, 1, 2, 3]:
            raise ValueError("columns must contain stages 0, 1, 2, 3 in order")
        return self


class KnowledgeGraphView(ContractModel):
    nodes: list[GraphNodeView]
    edges: list[GraphEdgeView]
    timeline: list[TimelineEntry]
    coverage: Literal["SEMANTIC_ONLY", "CHANGED_FILES", "FULL_SNAPSHOT"]
    source_commit_sha: GitOid | None = None
    extractor_version: str | None = None
    truncated: bool = False



# v4 workflow, product surface, and operations contracts.


class ListQuery(ContractModel):
    cursor: str | None = None
    limit: int = Field(default=50, ge=1, le=200)
    status: str | None = None
    task_node_id: Identifier | None = None


class PageInfo(ContractModel):
    next_cursor: str | None = None
    has_more: bool = False


class NodeListResponse(PageInfo):
    items: list[KnowledgeNodeView]
    total_count: NonNegativeInt


class NodeRevisionView(ContractModel):
    node_id: Identifier
    revision: PositiveInt
    content: KnowledgeContent
    changed_by: ActorSnapshot
    changed_at: AwareDatetime
    change_reason: str
    shared_source: SharedSourceProvenance | None = None


class RevisionListResponse(PageInfo):
    items: list[NodeRevisionView]


class ProposalListResponse(PageInfo):
    items: list[ProposalResponse]


class ReviewListResponse(PageInfo):
    items: list[ReviewPackageView]


class VerificationRunListResponse(PageInfo):
    items: list[VerificationRunView]


class MergeOperationListResponse(PageInfo):
    items: list[MergeOperationView]


class PoolListResponse(PageInfo):
    items: list[CreatePoolResponse]


class TaskCreateRequest(ContractModel):
    task_node_id: Identifier
    title: str = Field(min_length=1)
    description: str
    work_kind: Literal["CODE", "DOCUMENTATION"] = "CODE"
    assignee_user_ids: list[Identifier] = Field(default_factory=list)
    due_date: date | None = None
    milestone_id: UUID | None = None
    goal_node_ids: list[Identifier] = Field(default_factory=list)


class TaskView(ContractModel):
    task_node_id: Identifier
    planning_revision: PositiveInt
    title: str
    description: str
    work_kind: Literal["CODE", "DOCUMENTATION"]
    assignees: list[ActorSnapshot]
    due_date: date | None = None
    milestone_id: UUID | None = None
    goal_node_ids: list[Identifier]
    lifecycle: Literal["OPEN", "IN_PROGRESS", "DONE", "ARCHIVED"]


class TaskListResponse(PageInfo):
    items: list[TaskView]


class PlanningChangeRequest(ContractModel):
    expected_planning_revision: PositiveInt
    assignee_user_ids: list[Identifier]
    due_date: date | None = None
    milestone_id: UUID | None = None
    goal_node_ids: list[Identifier]
    reason: str = Field(min_length=1)


class PlanningChangeView(ContractModel):
    change_id: UUID
    task_node_id: Identifier
    status: Literal["PENDING", "APPLIED", "REJECTED", "CONFLICT", "NOTIFIED"]
    policy_revision: PositiveInt
    proposed: PlanningChangeRequest


class PlanningChangeListResponse(PageInfo):
    items: list[PlanningChangeView]


class DecisionRequest(ContractModel):
    decision: Literal["APPROVE", "REJECT", "REVOKE"]
    comment: str | None = None


class MilestoneCreateRequest(ContractModel):
    title: str = Field(min_length=1)
    target_date: date | None = None
    goal_node_ids: list[Identifier] = Field(default_factory=list)


class MilestoneView(MilestoneCreateRequest):
    milestone_id: UUID
    revision: PositiveInt
    completed_tasks: NonNegativeInt
    total_tasks: NonNegativeInt


class MilestoneUpdateRequest(MilestoneCreateRequest):
    expected_revision: PositiveInt


class MilestoneListResponse(PageInfo):
    items: list[MilestoneView]


class PolicyUpdateRequest(ContractModel):
    expected_revision: PositiveInt
    policy: AutomationPolicy
    review_reuse: Literal["NEVER", "DISJOINT_PATHS"] = "DISJOINT_PATHS"


class PolicyView(ContractModel):
    revision: PositiveInt
    policy: AutomationPolicy
    review_reuse: Literal["NEVER", "DISJOINT_PATHS"]
    inherited_org_revision: PositiveInt | None = None


class OrgPolicySnapshot(ContractModel):
    org_policy_revision: PositiveInt
    policy: AutomationPolicy
    review_reuse: Literal["NEVER", "DISJOINT_PATHS"] = "DISJOINT_PATHS"


class PolicyResolution(ContractModel):
    category: str
    effective_mode: AutomationMode
    policy_revision: PositiveInt
    action: Literal["APPLY", "QUEUE_APPROVAL", "NOTIFY"]


class RepositoryRegisterRequest(ContractModel):
    repository_id: Identifier
    connector_id: Identifier
    remote_reference: Identifier
    default_branch: Identifier
    credential_reference: Identifier
    initial_probe_requires_head: bool = False  # True for external imports.


class RepositoryView(ContractModel):
    repository_id: Identifier
    default_branch: Identifier
    state: Literal["CONNECTING", "READY", "ERROR", "ARCHIVED"]
    connector_id: Identifier
    capabilities: list[Literal["SNAPSHOT", "CANDIDATE_BUILD", "VERIFICATION", "REF_CAS", "FENCE", "RECONCILE"]]
    last_error: str | None = None


class RepositoryListResponse(PageInfo):
    items: list[RepositoryView]


class RepositoryAccessUpdateRequest(ContractModel):
    credential_reference: Identifier


class RepositoryProbeResult(ContractModel):
    object_format: Literal["sha1", "sha256"]
    state: Literal["READY", "ERROR"]
    capabilities: list[Literal["SNAPSHOT", "CANDIDATE_BUILD", "VERIFICATION", "REF_CAS", "FENCE", "RECONCILE"]]
    error: str | None = None
    expected_initial_head_sha: GitOid | None = None
    observed_head_sha: GitOid | None = None

    @model_validator(mode="after")
    def validate_oid_format(self):
        for head in (self.expected_initial_head_sha, self.observed_head_sha):
            if head is not None and len(head) != (40 if self.object_format == "sha1" else 64):
                raise ValueError("probe head must match repository object format")
        return self


class RepositoryConnectionView(ContractModel):
    repository_id: Identifier
    connector_id: Identifier
    remote_reference: Identifier
    credential_reference: Identifier
    object_format: Literal["sha1", "sha256"] | None = None
    state: Literal["CONNECTING", "READY", "ERROR", "ARCHIVED"]


class PoolDeletionRequest(ContractModel):
    expected_pool_revision: PositiveInt
    confirmation_project_id: Identifier
    retention_days: NonNegativeInt
    reason: str


class PoolDeletionEvidenceRequest(ContractModel):
    stage: Literal["DRAINED", "ARTIFACTS_PURGED"]
    receipt_id: Identifier
    observed_at: AwareDatetime
    # Pool-scoped deletion coordinator attests the stage, not an end-user checkbox.


DeletionState = Literal["REQUESTED", "DRAINING", "WAITING_RECOVERY", "RETENTION", "PURGING", "DELETED", "FAILED"]


class PoolDeletionView(ContractModel):
    deletion_id: UUID
    state: DeletionState
    retryable: bool
    blocking_operation_ids: list[UUID]
    next_action: str


class ImportRequest(ContractModel):
    source_kind: Literal["MARKDOWN", "REPOSITORY", "ORG_SHARED"]
    source_reference: Identifier
    source_revision: str
    requested_node_prefix: Identifier
    source_commit_sha: GitOid | None = None
    files: list[ImportFileItemRequest] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_file_import(self):
        if self.files and (self.source_kind != "REPOSITORY" or not self.source_commit_sha):
            raise ValueError("per-file imports require a repository commit")
        if len({item.file_path for item in self.files}) != len(self.files):
            raise ValueError("duplicate import file path")
        return self


class ImportView(ContractModel):
    import_id: UUID
    state: Literal["QUEUED", "QUARANTINED", "PROPOSALS_READY", "FAILED"]
    proposal_ids: list[UUID]
    redaction_report_id: UUID | None = None
    file_results: list[ImportFileProposalItem] = Field(default_factory=list)


class SharedSourceProvenance(ContractModel):
    source_pool_id: UUID
    source_node_id: Identifier
    source_revision: PositiveInt
    source_title: str
    source_content_hash: Hash256
    source_available: bool


class TestSuiteCreateRequest(ContractModel):
    repository_id: Identifier
    commit_sha: GitOid
    paths: list[str] = Field(min_length=1)
    entrypoint: list[str] = Field(min_length=1)
    environment_digest: Hash256
    title: str
    # Source can be the task's own tests. Approval promotes this pinned version.


class TestSuiteView(ContractModel):
    suite_version_id: UUID
    definition: TestSuiteCreateRequest
    definition_hash: Hash256
    state: Literal["DRAFT", "APPROVED", "RETIRED"]
    submitted_by: Identifier
    approved_by: Identifier | None = None
    approved_at: AwareDatetime | None = None


class TestSuiteListResponse(PageInfo):
    items: list[TestSuiteView]


class VerificationPlanCreateRequest(ContractModel):
    task_node_id: Identifier
    work_kind: Literal["CODE", "DOCUMENTATION"]
    checks: list[RequiredCheck] = Field(default_factory=list)
    document_path_allowlist: list[str] = Field(default_factory=list)
    reason: str

    @model_validator(mode="after")
    def unique_checks(self):
        if len({c.check_id for c in self.checks}) != len(self.checks):
            raise ValueError("check_id must be unique")
        return self


class VerificationPlanView(ContractModel):
    plan_id: UUID
    definition: VerificationPlanCreateRequest
    plan_hash: Hash256
    state: Literal["DRAFT", "APPROVED", "RETIRED"]
    missing_requirements: list[str]
    approved_by: Identifier | None = None
    approved_binding_manifest_hash: Hash256 | None = None


class VerificationPlanListResponse(PageInfo):
    items: list[VerificationPlanView]


class ManualEvidenceRequest(ContractModel):
    check_id: Identifier
    outcome: Literal["PASSED", "FAILED"]
    evidence_artifact_id: Identifier
    attested_scope_hash: Hash256
    comment: str
    replaces_evidence_id: UUID | None = Field(
        default=None, description="같은 실행·검사·범위에서 격리된 직전 증거를 대체할 때 지정"
    )
    # Actor comes from delegated authentication; checks source author separation.


class ManualEvidenceView(ContractModel):
    evidence_id: UUID
    run_id: UUID
    check_id: Identifier
    outcome: Literal["PASSED", "FAILED"]
    actor_user_id: Identifier
    attested_scope_hash: Hash256
    recorded_at: AwareDatetime
    reused_from_evidence_id: UUID | None = None
    replaces_evidence_id: UUID | None = None


class RunCheckView(ContractModel):
    """Read projection. Restricted fields are omitted for guests."""
    check_id: Identifier
    evidence_kind: Literal["AUTOMATED", "MANUAL"]
    outcome: Literal["PASSED", "FAILED", "SKIPPED", "ERROR"]
    failure_reason: str | None = None
    evidence_artifact_id: Identifier | None = None
    redaction_state: Literal["PENDING", "CLEAN", "REDACTED", "QUARANTINED"] | None = None


class ManualEvidenceDetail(ManualEvidenceView):
    """Reviewer-only projection, including preserved replacement history."""
    comment: str
    evidence_artifact_id: Identifier


class VerificationResultsView(ContractModel):
    run_id: UUID
    status: Literal["QUEUED", "RUNNING", "WAITING_EVIDENCE", "COMPLETED", "FAILED", "CANCELLED"]
    checks: list[RunCheckView] = Field(description="현재 검사별 결과. 대체된 과거 증거는 집계하지 않음")
    pending_check_ids: list[Identifier] = Field(description="결과·증거 제출, 검열 또는 수동 대체 대기")
    manual_evidence: list[ManualEvidenceDetail] | None = Field(
        default=None, description="REVIEWER 이상에게만 제출자·의견·대체 이력 제공"
    )
    log_artifact_id: Identifier | None = Field(default=None, description="DEVELOPER 이상. 파일 권한 별도 검사")


class ReviewDecisionView(ContractModel):
    decision_revision: PositiveInt
    decision: Literal["APPROVE", "REQUEST_CHANGES", "REVOKE"]
    actor: ActorSnapshot
    decided_at: AwareDatetime
    comment: str | None = None


class ReviewCommentRequest(ContractModel):
    body: str = Field(min_length=1)
    node_id: Identifier | None = None
    file_path: str | None = None
    line: PositiveInt | None = None


class ReviewCommentView(ReviewCommentRequest):
    comment_id: UUID
    author: ActorSnapshot
    created_at: AwareDatetime


class ReviewReuseAssessment(ContractModel):
    review_id: UUID
    verdict: Literal["REUSABLE", "REAPPROVAL_REQUIRED"]
    source_scope_unchanged: bool
    no_conflict_resolution: bool
    impact_coverage_complete: bool
    target_changes_disjoint: bool
    evidence_artifact_id: Identifier
    reasons: list[str]


class ReviewExplanationRequest(ContractModel):
    verification_id: UUID
    locale: str = "ko"


class ReviewExplanationView(ContractModel):
    explanation_id: UUID
    review_id: UUID
    verification_id: UUID
    generation_version: PositiveInt
    state: Literal["QUEUED", "READY", "FAILED"]
    story_summary: str | None = None
    visual_sequence_mermaid: str | None = None
    checklist: list[SpecComplianceItem] = Field(default_factory=list)
    provider_model: str | None = None
    prompt_version: str | None = None
    created_at: AwareDatetime


class RecoveryRequest(ContractModel):
    action: Literal["RECONCILE", "CANCEL", "RESUME"]
    reason: str = Field(min_length=1)


class RecoveryView(ContractModel):
    recovery_id: UUID
    operation_id: UUID
    action: Literal["RECONCILE", "CANCEL", "RESUME"]
    state: Literal["QUEUED", "INSPECTING", "WAITING_FENCE", "WAITING_OPERATOR", "RESOLVED", "FAILED"]
    observed_head_sha: GitOid | None = None
    affected_branch: str
    blocked_node_ids: list[Identifier]
    next_actions: list[str]
    updated_at: AwareDatetime
    merge_outcome: Literal["COMMITTED", "ABORTED"] | None = None
    reservation_released: bool = False


class ConnectorWriteReceipt(ContractModel):
    operation_id: UUID
    repository_id: Identifier
    target_branch: Identifier
    fence_token: PositiveInt
    expected_target_head_sha: GitOid
    candidate_commit_sha: GitOid
    observed_target_head_sha: GitOid
    writer_state: Literal["ACTIVE", "FENCED", "UNKNOWN"]
    operation_outcome: Literal["APPLIED", "NOT_APPLIED", "UNKNOWN"]
    candidate_is_ancestor: bool
    connector_receipt_id: Identifier
    evidence_artifact_id: Identifier
    observed_at: AwareDatetime
    # Authenticated repository adapter attestation; raw journal storage is outside core.


class RecoveryEvidenceRequest(ConnectorWriteReceipt):
    fence_evidence_artifact_id: Identifier | None = None
    fence_verified: bool = False
    journal_verified: bool = False


class RecoveryListResponse(PageInfo):
    items: list[RecoveryView]


class CanvasDrilldown(ContractModel):
    requirements: list[GraphNodeView]
    features: list[GraphNodeView]
    contracts: list[GraphNodeView]
    code_locations: list[str]
    tasks: list[TaskView]


class GraphNodeView(ContractModel):
    node_id: Identifier
    node_type: NodeTypeEnum
    title: str
    revision: PositiveInt
    assignees: list[ActorSnapshot] = Field(default_factory=list)


class TimelineEntry(ContractModel):
    occurred_at: AwareDatetime
    actor_display_name: str
    node_id: Identifier
    revision: PositiveInt
    summary: str


class ImpactColumn(ContractModel):
    stage: Literal[0, 1, 2, 3]
    title: str
    items: list[ImpactItem]


class ModelUsage(ContractModel):
    provider_model: str
    prompt_version: str
    input_tokens: NonNegativeInt
    output_tokens: NonNegativeInt


class RagConfigurationRequest(ContractModel):
    expected_revision: NonNegativeInt
    generation_model: Identifier
    embedding_model: Identifier
    embedding_dimensions: Literal[1536]
    send_embedding_dimensions: StrictBool = False
    prompt_version: Identifier
    max_context_tokens: PositiveInt
    max_graph_nodes: PositiveInt
    credential_reference: Identifier


class RagConfigurationView(ContractModel):
    revision: PositiveInt
    generation_model: Identifier
    embedding_model: Identifier
    embedding_dimensions: Literal[1536]
    send_embedding_dimensions: StrictBool = False
    prompt_version: Identifier
    max_context_tokens: PositiveInt
    max_graph_nodes: PositiveInt


class IndexJobRequest(ContractModel):
    node_ids: list[Identifier] = Field(default_factory=list)
    reason: str


class IndexJobView(ContractModel):
    job_id: UUID
    state: Literal["QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "WAITING_APPROVAL", "NOTIFIED", "REJECTED"]
    model_config_revision: PositiveInt
    pending_nodes: NonNegativeInt
    failed_nodes: NonNegativeInt
    error: str | None = None


class IndexJobListResponse(PageInfo):
    items: list[IndexJobView]


class DriftAnalysisRequest(ContractModel):
    task_node_id: Identifier
    code_snapshot: CodeSnapshotPayload


class DriftFinding(ContractModel):
    node_id: Identifier
    revision: PositiveInt
    category: Literal["MATCH", "VIOLATION", "SPEC_GAP", "INSUFFICIENT_EVIDENCE"]
    explanation: str
    evidence_locations: list[str]
    confidence: float = Field(ge=0, le=1)


class DriftAnalysisView(ContractModel):
    analysis_id: UUID
    state: Literal["QUEUED", "RUNNING", "READY", "FAILED"]
    findings: list[DriftFinding]
    proposal_ids: list[UUID]
    usage: ModelUsage | None = None
    analyzed_commit_sha: GitOid | None = None
    pack_id: UUID | None = None

    @model_validator(mode="after")
    def result_provenance(self):
        if self.state == "READY" and (self.pack_id is None or self.analyzed_commit_sha is None):
            raise ValueError("completed analysis requires the analyzed commit and pack")
        return self


class RedactionReportView(ContractModel):
    report_id: UUID
    state: Literal["CLEAN", "REDACTED", "QUARANTINED"]
    rule_version: str
    finding_categories: list[str]
    replacement_count: NonNegativeInt
    sanitized_artifact_id: Identifier | None = None
    pool_id: UUID | None = None
    source_import_id: UUID | None = None
    counts_by_category: dict[str, NonNegativeInt] = Field(default_factory=dict)
    detail_included: bool = False
    findings: list[RedactionFinding] = Field(default_factory=list)

    @model_validator(mode="after")
    def gate_details(self):
        if not self.detail_included and self.findings:
            raise ValueError("individual findings require detail access")
        if self.counts_by_category and sum(self.counts_by_category.values()) != self.replacement_count:
            raise ValueError("category totals must match replacement_count")
        if self.state == "REDACTED" and self.sanitized_artifact_id is None:
            raise ValueError("published redaction requires confirmed copy ID")
        return self


class RedactionScanRequest(ContractModel):
    artifact_id: Identifier


class WorkspaceSessionCreateRequest(ContractModel):
    task_node_id: Identifier
    repository_id: Identifier
    provider_profile_id: Identifier
    context_pack_id: UUID


class WorkspaceSessionView(ContractModel):
    session_id: Identifier
    task_node_id: Identifier
    state: Literal["STARTING", "SUSPENDED", "READY", "RUNNING", "WAITING_INPUT", "STOPPED", "FAILED"]
    head_commit_sha: GitOid | None = None
    last_activity_cursor: NonNegativeInt


class AgentTurnRequest(ContractModel):
    message: str = Field(min_length=1)
    context_pack_id: UUID


class AgentTurnView(ContractModel):
    turn_id: UUID
    state: Literal["QUEUED", "RUNNING", "WAITING_INPUT", "COMPLETED", "STOPPED", "FAILED"]
    activity_cursor: NonNegativeInt


class WorkspaceSessionListResponse(PageInfo):
    items: list[WorkspaceSessionView]


class ArtifactRegisterRequest(ContractModel):
    artifact_id: Identifier
    storage_reference: Identifier
    content_hash: Hash256
    kind: Literal["SOURCE", "CANDIDATE", "TEST_LOG", "EVIDENCE", "SANITIZED"]
    repository_id: Identifier | None = None
    commit_sha: GitOid | None = None


class ArtifactView(ContractModel):
    artifact_id: Identifier
    content_hash: Hash256
    kind: Literal["SOURCE", "CANDIDATE", "TEST_LOG", "EVIDENCE", "SANITIZED"]
    redaction_state: Literal["PENDING", "CLEAN", "REDACTED", "QUARANTINED"]


class TaskLifecycleRequest(ContractModel):
    expected_lifecycle: Literal["OPEN", "IN_PROGRESS", "DONE", "ARCHIVED"]
    lifecycle: Literal["OPEN", "IN_PROGRESS", "DONE", "ARCHIVED"]
    reason: str = Field(min_length=1)


class TaskCreationProposalRequest(ContractModel):
    task: TaskCreateRequest
    reason: str = Field(min_length=1)


class TaskCreationProposalView(ContractModel):
    proposal_id: UUID
    proposed: TaskCreationProposalRequest
    status: Literal["PENDING", "APPLIED", "REJECTED", "CONFLICT", "NOTIFIED"]
    effective_policy_revision: PositiveInt


class TaskCreationProposalListResponse(PageInfo):
    items: list[TaskCreationProposalView]


class ActivityPage(PageInfo):
    events: list[ActivityRecord]


class OperatorJobView(ContractModel):
    job_id: UUID
    state: Literal["WAITING_GAP", "QUEUED", "PROCESSING", "SUCCEEDED", "FAILED_RETRYABLE", "DEAD_LETTER"]
    missing_sequence_numbers: list[PositiveInt] = Field(default_factory=list)
    attempt_count: NonNegativeInt
    last_error: str | None = None


class ImportFileItemRequest(ContractModel):
    file_path: str = Field(min_length=1)
    operation: Literal["CREATE_NODE", "UPDATE_NODE"]
    target_node_id: Identifier
    base_revision: NonNegativeInt = 0
    node_type: NodeTypeEnum | None = None
    min_role: RoleEnum = RoleEnum.GUEST
    content_artifact_id: Identifier | None = None

    @model_validator(mode="after")
    def valid_file_operation(self):
        if self.operation == "CREATE_NODE" and (
            self.base_revision != 0 or self.node_type is None
        ):
            raise ValueError("CREATE_NODE requires base_revision=0 and node_type")
        if self.operation == "UPDATE_NODE" and self.base_revision < 1:
            raise ValueError("UPDATE_NODE requires base_revision >= 1")
        return self


class ImportFileProposalItem(ContractModel):
    file_path: str = Field(min_length=1)
    source_commit_sha: GitOid
    target_node_id: Identifier
    base_revision: NonNegativeInt
    proposal_id: UUID | None = None
    resulting_revision: PositiveInt | None = None
    status: Literal["PROPOSED", "CONFLICT", "SKIPPED", "ERROR"]
    error_code: ErrorCode | None = None
    error_message: str | None = None
    observed_revision: NonNegativeInt | None = None

    @model_validator(mode="after")
    def conflict_versions(self):
        if self.status == "CONFLICT" and self.observed_revision is None:
            raise ValueError("a conflict requires the revision observed at intake")
        return self


class NodeSearchQuery(ListQuery):
    query: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None
    node_types: list[NodeTypeEnum] = Field(default_factory=list)
    include_archived: bool = False
    sort_by: Literal["UPDATED_AT_DESC", "TITLE_ASC"] = "UPDATED_AT_DESC"


class CandidateImpactEvidence(ContractModel):
    repository_id: Identifier
    target_branch: Identifier
    source_commit_sha: GitOid
    previous_target_head_sha: GitOid
    current_target_head_sha: GitOid
    candidate_commit_sha: GitOid
    target_is_descendant: bool
    conflict_resolved: bool
    changed_paths: list[str]
    target_changed_paths: list[str]
    impacted_paths: list[str]
    analyzed_relations: list[str] = Field(default_factory=list)
    analysis_scope: Literal["FULL_DEPENDENCY_GRAPH", "PARTIAL"]
    uncovered_paths: list[str] = Field(default_factory=list)
    analyzer_source: Identifier
    evidence_hash: Hash256

    @model_validator(mode="after")
    def verify_hash(self):
        if canonical_hash(self.model_dump(mode="json", exclude={"evidence_hash"})) != self.evidence_hash:
            raise ValueError("impact evidence hash mismatch")
        if self.analysis_scope == "FULL_DEPENDENCY_GRAPH" and self.uncovered_paths:
            raise ValueError("full coverage cannot contain uncovered paths")
        return self


class ContextPackRestoreQuery(ContractModel):
    task_node_id: Identifier
    session_id: Identifier


class ContextPackTransitionRequest(ContractModel):
    task_node_id: Identifier
    session_id: Identifier
    expected_pack_id: UUID
    pack_id: UUID


class IdempotencyLookupQuery(ContractModel):
    method: Literal["POST", "PUT", "PATCH", "DELETE"]
    canonical_path: str = Field(min_length=1)


class PoolDeletionLookupQuery(ContractModel):
    org_id: Identifier
    project_id: Identifier
    pool_id: UUID


class CursorPageQuery(ContractModel):
    cursor: str | None = None
    limit: int = Field(default=50, ge=1, le=200)


class ServicePrincipalScope(ContractModel):
    principal: Literal["service-api", "session-manager", "worker", "runner-controller", "runner", "provisioning", "core"]
    delegation_mode: Literal["CALLER_DELEGATED", "SERVICE_SCOPED"]
    allowed_capabilities: list[str] = Field(min_length=1)
    project_scoped: bool = True
    rejection_error: Literal["UNAUTHENTICATED", "FORBIDDEN"] = "FORBIDDEN"


class ServiceCredentialMatrixView(ContractModel):
    entries: list[ServicePrincipalScope] = Field(min_length=1)


class IdempotencyRecordView(ContractModel):
    idempotency_key: Identifier
    method: Literal["POST", "PUT", "PATCH", "DELETE"]
    canonical_path: str = Field(min_length=1)
    status: Literal["IN_PROGRESS", "COMPLETED", "FAILED"]
    result_resource_id: Identifier | None = None
    full_response_available: bool
    completed_at: AwareDatetime | None = None
    full_response_expires_at: AwareDatetime | None = None
    minimal_record_expires_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def check_retention(self):
        full, minimal = self.full_response_expires_at, self.minimal_record_expires_at
        if self.status == "IN_PROGRESS":
            if any(value is not None for value in (self.completed_at, full, minimal)):
                raise ValueError("unresolved requests have no retention deadline")
        elif (self.completed_at is None or full is None or minimal is None
              or full < self.completed_at + timedelta(days=30)
              or minimal < self.completed_at + timedelta(days=90) or minimal < full):
            raise ValueError("completed request must guarantee full and minimal retention")
        return self


class ActivityRecord(AgentActivityEvent):
    accepted_pack_id: UUID | None = None  # Historical records can lack this observation.


class ActivitySequenceQuery(ContractModel):
    sequence_no: PositiveInt
    request_key: Identifier


class ActivitySequenceStatusView(ContractModel):
    sequence_no: PositiveInt
    session_id: Identifier
    status: Literal["ACCEPTED", "NOT_ACCEPTED", "UNDETERMINED"]
    request_key_matches: bool | None
    accepted_pack_id: UUID | None = None
    job_id: UUID | None = None

    @model_validator(mode="after")
    def match_only_accepted_keys(self):
        if (self.status == "ACCEPTED") != (self.request_key_matches is not None):
            raise ValueError("only accepted sequences have a key to compare")
        if self.request_key_matches:
            if self.accepted_pack_id is None or self.job_id is None:
                raise ValueError("a matching accepted request requires its original receipt")
        elif self.accepted_pack_id is not None or self.job_id is not None:
            raise ValueError("only a matching accepted request may return receipt IDs")
        return self


class VerificationRunStartRequest(ContractModel):
    runner_principal: Identifier
    candidate_commit_sha: GitOid
    started_at: AwareDatetime


class MergeCancelRequest(ContractModel):
    reason: str = Field(min_length=1)
    expected_state: Literal["PREPARED"] = "PREPARED"


class StampUnavailableDetails(ContractModel):
    reason: Literal["CHECKS_IN_PROGRESS", "REQUIRED_CHECK_FAILED"]


class PreStartStampDetails(ContractModel):
    run_status: Literal["FAILED"]
    failure_reason: Literal["PRE_START_FAILURE"]


class SanitizedContentReceipt(ContractModel):
    artifact_id: Identifier
    pool_id: UUID
    source_artifact_id: Identifier
    content_hash: Hash256
    stored_at: AwareDatetime


class RedactionFinding(ContractModel):
    category: Identifier
    location: str



class PoolDeletionLookupView(ContractModel):
    deletion_id: UUID
    state: DeletionState


class EnvironmentDigestInput(ContractModel):
    runtime_image_digest: Hash256
    service_images: dict[str, Hash256] = Field(default_factory=dict)
    service_configs: dict[Identifier, dict[str, str | list[str]]] = Field(default_factory=dict)
    execution_config: dict[str, str | list[str]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_configured_services(self):
        if self.service_configs.keys() - self.service_images.keys():
            raise ValueError("configuration references an unknown auxiliary service")
        return self


class CheckEnvironmentRecord(ContractModel):
    check_id: Identifier
    test_suite_version: UUID
    environment_digest: Hash256


class VerificationPlanListQuery(ListQuery):
    status: Literal["DRAFT", "APPROVED", "RETIRED"] | None = None


class VerificationPlanNotReadyDetails(ContractModel):
    task_node_id: Identifier | None = None
    missing_requirements: list[
        Literal[
            "APPROVED_PLAN_REQUIRED",
            "APPROVED_REQUIREMENTS_REQUIRED",
            "APPROVED_SUITE_REQUIRED",
        ]
    ] = Field(min_length=1)


class ProtectedEnvironmentDigestPage(PageInfo):
    items: list[Hash256]
    page_complete: bool
    next_cursor: str | None

    @model_validator(mode="before")
    @classmethod
    def derive_has_more(cls, data):
        if isinstance(data, dict) and "has_more" not in data and "next_cursor" in data:
            return {**data, "has_more": data["next_cursor"] is not None}
        return data

    @model_validator(mode="after")
    def check_pagination(self):
        if self.page_complete != (self.next_cursor is None) or self.has_more == self.page_complete:
            raise ValueError("inconsistent protected digest pagination")
        return self


class ChangedFileSummary(ContractModel):
    path: str = Field(min_length=1)
    status: Literal["A", "M", "D", "R", "C", "T"]
    old_path: str | None = None


class TaskChangeRelevanceRequest(ContractModel):
    change_kind: Literal["CODE_CHANGE", "REFERENCE_GUIDANCE"]
    from_commit_sha: GitOid | None = None
    to_commit_sha: GitOid | None = None
    changed_paths: list[ChangedFileSummary] = Field(default_factory=list, max_length=1000)
    knowledge_node_id: Identifier | None = None
    knowledge_revision: PositiveInt | None = None

    @model_validator(mode="after")
    def coherent_change_scope(self):
        if self.change_kind == "CODE_CHANGE":
            if self.from_commit_sha is None or self.to_commit_sha is None:
                raise ValueError("CODE_CHANGE requires from_commit_sha and to_commit_sha")
            if self.knowledge_node_id is not None or self.knowledge_revision is not None:
                raise ValueError("CODE_CHANGE must not set knowledge_node_id or knowledge_revision")
        elif self.change_kind == "REFERENCE_GUIDANCE":
            if self.knowledge_node_id is None or self.knowledge_revision is None:
                raise ValueError(
                    "REFERENCE_GUIDANCE requires knowledge_node_id and knowledge_revision"
                )
            if self.from_commit_sha is not None or self.to_commit_sha is not None:
                raise ValueError(
                    "REFERENCE_GUIDANCE must not set from_commit_sha or to_commit_sha"
                )
            if self.changed_paths:
                raise ValueError("REFERENCE_GUIDANCE must not set changed_paths")
        return self


class TaskChangeRelevanceView(ContractModel):
    task_node_id: Identifier
    classification: Literal[
        "CONTRACT_OR_BUILD",
        "REQUIRED_GUIDANCE",
        "LOW_RELEVANCE",
        "UNDETERMINED",
    ]
    matched_node_ids: list[Identifier] = Field(default_factory=list)
    reason_summary: str | None = None


for _model in list(globals().values()):
    if isinstance(_model, type) and issubclass(_model, ContractModel):
        _model.model_rebuild()
del _model
