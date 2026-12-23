CREATE TABLE merge_operations (
    operation_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pool_id UUID NOT NULL REFERENCES knowledge_pools,
    task_node_id VARCHAR(128) NOT NULL,
    requested_by VARCHAR(128) NOT NULL,
    requested_membership_revision BIGINT NOT NULL CHECK (requested_membership_revision > 0),
    review_id UUID NOT NULL,
    verification_id UUID NOT NULL,
    repository_id VARCHAR(128) NOT NULL,
    target_branch TEXT NOT NULL,
    expected_target_head_sha VARCHAR(64) NOT NULL,
    candidate_commit_sha VARCHAR(64) NOT NULL,
    binding_manifest_hash CHAR(64) NOT NULL,
    fence_token BIGINT NOT NULL CHECK (fence_token > 0),
    state TEXT NOT NULL CHECK (state IN ('PREPARED','EXECUTING','CANCEL_REQUESTED','RECONCILING','COMMITTED','ABORTED')),
    reservation_deadline TIMESTAMPTZ NOT NULL,
    writer_principal TEXT,
    invalidation_code TEXT,
    cancellation_reason TEXT,
    executor_receipt_id TEXT,
    write_receipt JSONB, -- authenticated ConnectorWriteReceipt, bound to this operation
    receipt_principal TEXT,
    receipt_received_at TIMESTAMPTZ,
    observed_target_head_sha VARCHAR(64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (pool_id, fence_token),
    UNIQUE (pool_id, operation_id),
    FOREIGN KEY (pool_id, requested_by) REFERENCES actor_snapshots(pool_id, user_id),
    FOREIGN KEY (pool_id, task_node_id, review_id) REFERENCES review_packages(pool_id, task_node_id, review_id),
    FOREIGN KEY (pool_id, task_node_id, verification_id) REFERENCES verification_records(pool_id, task_node_id, verification_id),
    FOREIGN KEY (pool_id, repository_id) REFERENCES repositories(pool_id, repository_id)
);
CREATE UNIQUE INDEX one_active_merge_per_branch ON merge_operations(repository_id, target_branch)
    WHERE state IN ('PREPARED','EXECUTING','CANCEL_REQUESTED','RECONCILING');

CREATE TABLE merge_operation_bindings (
    operation_id UUID NOT NULL REFERENCES merge_operations,
    pool_id UUID NOT NULL,
    node_id VARCHAR(128) NOT NULL,
    revision INT NOT NULL,
    PRIMARY KEY (operation_id, node_id),
    FOREIGN KEY (pool_id, operation_id) REFERENCES merge_operations(pool_id, operation_id),
    FOREIGN KEY (pool_id, node_id, revision) REFERENCES node_revisions(pool_id, node_id, revision_number)
);
CREATE TABLE recovery_requests (
    recovery_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    operation_id UUID NOT NULL REFERENCES merge_operations,
    requested_by TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('RECONCILE','CANCEL','RESUME')),
    reason TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('QUEUED','INSPECTING','WAITING_FENCE','WAITING_OPERATOR','RESOLVED','FAILED')),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE recovery_evidence (
    recovery_id UUID NOT NULL REFERENCES recovery_requests,
    evidence_id UUID NOT NULL DEFAULT gen_random_uuid(),
    service_principal TEXT NOT NULL,
    evidence JSONB NOT NULL,
    journal_confirmed BOOLEAN NOT NULL DEFAULT FALSE,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (recovery_id, evidence_id)
);

CREATE UNIQUE INDEX one_open_recovery ON recovery_requests(operation_id)
    WHERE state NOT IN ('RESOLVED','FAILED');

CREATE TABLE connector_receipts (
    operation_id UUID NOT NULL REFERENCES merge_operations,
    service_principal TEXT NOT NULL,
    connector_receipt_id TEXT NOT NULL,
    receipt JSONB NOT NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT statement_timestamp(),
    PRIMARY KEY (operation_id,service_principal,connector_receipt_id)
);
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON connector_receipts
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON recovery_evidence
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();

-- Compare only authenticated HEAD observations made after the adapter bound this candidate.
ALTER TABLE verification_runs ADD COLUMN candidate_bound_at TIMESTAMPTZ;
CREATE FUNCTION stamp_candidate_binding() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.binding IS NULL AND NEW.binding IS NOT NULL THEN
        NEW.candidate_bound_at := clock_timestamp();
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER candidate_binding_time BEFORE UPDATE OF binding ON verification_runs
    FOR EACH ROW EXECUTE FUNCTION stamp_candidate_binding();

ALTER TABLE repositories ADD COLUMN head_observed_at TIMESTAMPTZ;
CREATE FUNCTION stamp_probe_head() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.head_observed_at := clock_timestamp();
    RETURN NEW;
END;
$$;
CREATE TRIGGER repository_head_time BEFORE UPDATE OF last_observed_head_sha ON repositories
    FOR EACH ROW EXECUTE FUNCTION stamp_probe_head();
