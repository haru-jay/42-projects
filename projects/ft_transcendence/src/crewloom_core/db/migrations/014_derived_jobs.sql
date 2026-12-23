CREATE TABLE derived_jobs (
    job_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    pool_id uuid NOT NULL REFERENCES knowledge_pools,
    kind text NOT NULL CHECK (kind IN ('INDEX', 'DRIFT', 'REVIEW_EXPLANATION')),
    input_fingerprint text NOT NULL,
    payload jsonb NOT NULL,
    state text NOT NULL CHECK (state IN ('QUEUED','RUNNING','READY','FAILED','WAITING_APPROVAL','NOTIFIED','REJECTED')),
    result jsonb,
    error text,
    requested_by text NOT NULL,
    membership_revision bigint NOT NULL,
    attempts integer NOT NULL DEFAULT 0,
    claim_token uuid,
    locked_until timestamptz,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    UNIQUE(pool_id, kind, requested_by, membership_revision, input_fingerprint),
    FOREIGN KEY(pool_id, requested_by) REFERENCES actor_snapshots(pool_id,user_id),
    CHECK ((state='RUNNING') = (claim_token IS NOT NULL)),
    CHECK ((state='RUNNING') = (locked_until IS NOT NULL)),
    CHECK (state<>'READY' OR result IS NOT NULL)
);
CREATE INDEX derived_jobs_ready ON derived_jobs(created_at,job_id) WHERE state IN ('QUEUED','RUNNING');
