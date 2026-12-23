-- Immutable review explanation versions.
CREATE TABLE review_explanation_requests (
    explanation_id UUID PRIMARY KEY REFERENCES derived_jobs(job_id),
    pool_id UUID NOT NULL,
    task_node_id TEXT NOT NULL,
    review_id UUID NOT NULL,
    verification_id UUID NOT NULL,
    generation_version INT NOT NULL CHECK (generation_version > 0),
    locale TEXT NOT NULL,
    UNIQUE (review_id, generation_version),
    UNIQUE (explanation_id, review_id, verification_id, generation_version),
    FOREIGN KEY (pool_id, task_node_id, review_id)
        REFERENCES review_packages(pool_id, task_node_id, review_id),
    FOREIGN KEY (pool_id, task_node_id, verification_id)
        REFERENCES verification_records(pool_id, task_node_id, verification_id)
);

CREATE TABLE review_explanations (
    explanation_id UUID PRIMARY KEY,
    review_id UUID NOT NULL,
    verification_id UUID NOT NULL,
    generation_version INT NOT NULL,
    content JSONB NOT NULL,
    provider_model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (explanation_id, review_id, verification_id, generation_version)
        REFERENCES review_explanation_requests(explanation_id, review_id, verification_id, generation_version)
);
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON review_explanations
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON review_explanation_requests
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
ALTER TABLE derived_jobs ADD CONSTRAINT drift_ready_provenance CHECK (
    kind <> 'DRIFT' OR state <> 'READY' OR
    (result->>'analyzed_commit_sha' IS NOT NULL AND result->>'pack_id' IS NOT NULL)
);
