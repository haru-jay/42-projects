CREATE TABLE review_packages (
    review_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pool_id UUID NOT NULL,
    task_node_id VARCHAR(128) NOT NULL,
    verification_id UUID NOT NULL,
    review_round INT NOT NULL CHECK (review_round > 0),
    created_by VARCHAR(128) NOT NULL,
    change_scope_hash CHAR(64) NOT NULL,
    approval_scope JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (pool_id, task_node_id, review_id),
    UNIQUE (pool_id, task_node_id, review_round),
    FOREIGN KEY (pool_id, task_node_id, verification_id)
        REFERENCES verification_records(pool_id, task_node_id, verification_id)
);
ALTER TABLE verification_runs ADD COLUMN revalidate_review_id UUID
    GENERATED ALWAYS AS ((request->>'revalidate_review_id')::uuid) STORED;
ALTER TABLE verification_runs ADD CONSTRAINT revalidate_review_same_task
    FOREIGN KEY (pool_id, task_node_id, revalidate_review_id)
    REFERENCES review_packages(pool_id, task_node_id, review_id);
CREATE TABLE review_decisions (
    review_id UUID NOT NULL REFERENCES review_packages,
    decision_revision INT NOT NULL CHECK (decision_revision > 0),
    decision TEXT NOT NULL CHECK (decision IN ('APPROVE','REQUEST_CHANGES','REVOKE')),
    actor JSONB NOT NULL,
    comment TEXT,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (review_id, decision_revision)
);
CREATE TABLE review_comments (
    comment_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    review_id UUID NOT NULL REFERENCES review_packages,
    location_and_body JSONB NOT NULL,
    author JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX review_comment_history ON review_comments(review_id, created_at, comment_id);
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON review_packages
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON review_decisions
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON review_comments
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
