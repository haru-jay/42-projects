CREATE TABLE test_suite_versions (
    suite_version_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pool_id UUID NOT NULL,
    repository_id VARCHAR(128) NOT NULL,
    definition JSONB NOT NULL,
    definition_hash CHAR(64) NOT NULL,
    submitted_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (pool_id, suite_version_id),
    FOREIGN KEY (pool_id, repository_id) REFERENCES repositories(pool_id, repository_id)
);
CREATE TABLE test_suite_decisions (
    suite_version_id UUID NOT NULL REFERENCES test_suite_versions,
    decision_revision INT NOT NULL CHECK (decision_revision > 0),
    decision TEXT NOT NULL CHECK (decision IN ('APPROVE','REJECT','REVOKE')),
    actor_id TEXT NOT NULL,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    comment TEXT,
    PRIMARY KEY (suite_version_id, decision_revision)
);
CREATE TABLE verification_plans (
    plan_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pool_id UUID NOT NULL,
    task_node_id VARCHAR(128) NOT NULL,
    definition JSONB NOT NULL, -- VerificationPlanCreateRequest
    plan_hash CHAR(64) NOT NULL,
    created_xid XID8 NOT NULL DEFAULT pg_current_xact_id(),
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (pool_id, task_node_id, plan_id),
    UNIQUE (pool_id, plan_id),
    FOREIGN KEY (pool_id, task_node_id) REFERENCES tasks
);
-- Atomic approval switches this pointer and appends both decision records.
CREATE TABLE task_approved_plans (
    pool_id UUID NOT NULL,
    task_node_id VARCHAR(128) NOT NULL,
    plan_id UUID NOT NULL,
    PRIMARY KEY (pool_id, task_node_id),
    FOREIGN KEY (pool_id, task_node_id, plan_id) REFERENCES verification_plans(pool_id, task_node_id, plan_id)
);
CREATE TABLE verification_plan_checks (
    pool_id UUID NOT NULL,
    plan_id UUID NOT NULL,
    check_id VARCHAR(128) NOT NULL,
    evidence_kind TEXT NOT NULL CHECK (evidence_kind IN ('AUTOMATED','MANUAL')),
    suite_version_id UUID,
    node_id VARCHAR(128),
    criterion_id VARCHAR(128),
    definition JSONB NOT NULL,
    PRIMARY KEY (pool_id, plan_id, check_id),
    FOREIGN KEY (pool_id, plan_id) REFERENCES verification_plans(pool_id, plan_id),
    FOREIGN KEY (pool_id, suite_version_id) REFERENCES test_suite_versions(pool_id, suite_version_id),
    FOREIGN KEY (pool_id, node_id) REFERENCES knowledge_nodes,
    CHECK ((node_id IS NULL) = (criterion_id IS NULL)),
    CHECK ((evidence_kind='AUTOMATED' AND suite_version_id IS NOT NULL)
        OR (evidence_kind='MANUAL' AND suite_version_id IS NULL))
);
CREATE TABLE verification_plan_decisions (
    plan_id UUID NOT NULL REFERENCES verification_plans,
    decision_revision INT NOT NULL CHECK (decision_revision > 0),
    decision TEXT NOT NULL CHECK (decision IN ('APPROVE','REJECT','REVOKE')),
    actor_id TEXT NOT NULL,
    approved_binding_manifest_hash CHAR(64),
    decided_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    comment TEXT,
    PRIMARY KEY (plan_id, decision_revision),
    CHECK ((decision='APPROVE') = (approved_binding_manifest_hash IS NOT NULL))
);

CREATE VIEW test_suite_status AS
    SELECT s.*, CASE d.decision WHEN 'APPROVE' THEN 'APPROVED'
        WHEN 'REJECT' THEN 'RETIRED' WHEN 'REVOKE' THEN 'RETIRED' ELSE 'DRAFT' END AS state,
        CASE WHEN d.decision='APPROVE' THEN d.actor_id END AS approved_by,
        CASE WHEN d.decision='APPROVE' THEN d.decided_at END AS approved_at,
        coalesce(d.decision_revision, 0) AS decision_revision
    FROM test_suite_versions s LEFT JOIN LATERAL (
        SELECT * FROM test_suite_decisions WHERE suite_version_id=s.suite_version_id
        ORDER BY decision_revision DESC LIMIT 1
    ) d ON true;

CREATE VIEW verification_plan_status AS
    SELECT p.*, CASE d.decision WHEN 'APPROVE' THEN 'APPROVED'
        WHEN 'REJECT' THEN 'RETIRED' WHEN 'REVOKE' THEN 'RETIRED' ELSE 'DRAFT' END AS state,
        CASE WHEN d.decision='APPROVE' THEN d.actor_id END AS approved_by,
        d.approved_binding_manifest_hash, coalesce(d.decision_revision, 0) AS decision_revision
    FROM verification_plans p LEFT JOIN LATERAL (
        SELECT * FROM verification_plan_decisions WHERE plan_id=p.plan_id
        ORDER BY decision_revision DESC LIMIT 1
    ) d ON true;

CREATE TRIGGER plan_creation_xid BEFORE INSERT ON verification_plans
    FOR EACH ROW EXECUTE FUNCTION stamp_creation_transaction();
CREATE FUNCTION require_plan_creation_transaction() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM core.verification_plans
        WHERE pool_id=NEW.pool_id AND plan_id=NEW.plan_id AND created_xid=pg_current_xact_id()) THEN
        RAISE EXCEPTION 'cannot append to a sealed verification plan';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER check_creation_tx BEFORE INSERT ON verification_plan_checks
    FOR EACH ROW EXECUTE FUNCTION require_plan_creation_transaction();
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON test_suite_versions
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON test_suite_decisions
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON verification_plans
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON verification_plan_checks
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON verification_plan_decisions
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
