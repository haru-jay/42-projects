CREATE TABLE verification_runs (
    run_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pool_id UUID NOT NULL, task_node_id TEXT NOT NULL, repository_id TEXT NOT NULL,
    requested_by TEXT NOT NULL, requested_membership_revision BIGINT NOT NULL CHECK(requested_membership_revision > 0),
    pack_id UUID NOT NULL, plan_id UUID NOT NULL, request JSONB NOT NULL,
    binding_manifest_hash CHAR(64) NOT NULL, plan_hash CHAR(64) NOT NULL, change_scope_hash CHAR(64) NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('QUEUED','RUNNING','WAITING_EVIDENCE','COMPLETED','FAILED','CANCELLED')),
    failure_reason TEXT CHECK (failure_reason IS NULL OR (failure_reason='PRE_START_FAILURE' AND state='FAILED' AND checks_started_at IS NULL)),
    candidate_commit_sha TEXT, binding JSONB, source_authors JSONB, scope_hashes JSONB NOT NULL DEFAULT '{}',
    assessment JSONB, candidate_bound_by TEXT, bound_at TIMESTAMPTZ,
    project_wide_build_config_dependency_files_changed BOOLEAN,
    trusted_runner_principal TEXT, runner_assigned_at TIMESTAMPTZ, checks_started_at TIMESTAMPTZ,
    cancelled_by TEXT, cancellation_reason TEXT, cancelled_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE(pool_id,task_node_id,run_id),
    CHECK((binding IS NULL) = (candidate_bound_by IS NULL) AND (binding IS NULL) = (bound_at IS NULL)
          AND (binding IS NULL) = (candidate_commit_sha IS NULL)),
    CHECK((state='CANCELLED') = (cancelled_at IS NOT NULL)),
    CHECK((runner_assigned_at IS NULL) = (trusted_runner_principal IS NULL)),
    FOREIGN KEY(pool_id,requested_by) REFERENCES actor_snapshots(pool_id,user_id),
    FOREIGN KEY(pool_id,repository_id) REFERENCES repositories(pool_id,repository_id),
    FOREIGN KEY(pool_id,task_node_id,pack_id) REFERENCES context_packs(pool_id,task_node_id,pack_id),
    FOREIGN KEY(pool_id,task_node_id,plan_id) REFERENCES verification_plans(pool_id,task_node_id,plan_id)
);
ALTER TABLE tasks ADD FOREIGN KEY(pool_id,task_node_id,active_run_id) REFERENCES verification_runs(pool_id,task_node_id,run_id);
CREATE TABLE verification_results (
    run_id UUID PRIMARY KEY REFERENCES verification_runs, authenticated_principal TEXT NOT NULL,
    result JSONB NOT NULL, received_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE manual_evidence (
    evidence_id UUID PRIMARY KEY DEFAULT gen_random_uuid(), run_id UUID NOT NULL REFERENCES verification_runs,
    check_id TEXT NOT NULL, actor_user_id TEXT NOT NULL, payload JSONB NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(), reused_from_evidence_id UUID REFERENCES manual_evidence,
    UNIQUE(run_id,check_id)
);
CREATE TABLE verification_records (
    verification_id UUID PRIMARY KEY, pool_id UUID NOT NULL, task_node_id TEXT NOT NULL,
    run_id UUID NOT NULL UNIQUE, stamp JSONB NOT NULL, UNIQUE(pool_id,task_node_id,verification_id),
    FOREIGN KEY(pool_id,task_node_id,run_id) REFERENCES verification_runs(pool_id,task_node_id,run_id)
);
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON verification_results FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON manual_evidence FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON verification_records FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
