-- The privileged purger removes the confirmed session before its packs.
-- Cascades erase the queued observations and rejection records in the same transaction.
CREATE INDEX session_activity_lookup ON session_current_packs(pool_id,session_id);

CREATE TABLE closed_activity_attempts (
    pool_id uuid NOT NULL,
    task_node_id varchar(128) NOT NULL,
    session_id varchar(128) NOT NULL,
    sequence_no bigint NOT NULL CHECK (sequence_no > 0),
    request_key varchar(128) NOT NULL,
    PRIMARY KEY (pool_id,session_id,sequence_no,request_key),
    FOREIGN KEY (pool_id,task_node_id,session_id) REFERENCES session_current_packs ON DELETE CASCADE
);

CREATE TABLE operator_jobs (
    job_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    pool_id uuid NOT NULL,
    task_node_id varchar(128) NOT NULL,
    session_id varchar(128) NOT NULL,
    sequence_no bigint NOT NULL CHECK (sequence_no > 0),
    producer_id varchar(128) NOT NULL,
    event_id varchar(128) NOT NULL,
    request_key varchar(128) NOT NULL,
    correction_of_request_key varchar(128),
    payload_hash char(64) NOT NULL,
    payload jsonb NOT NULL,
    accepted_pack_id uuid NOT NULL,
    queued_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    state text NOT NULL DEFAULT 'QUEUED' CHECK (state IN ('QUEUED','PROCESSING','SUCCEEDED','FAILED_RETRYABLE','DEAD_LETTER')),
    attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    last_error text,
    UNIQUE (pool_id,session_id,sequence_no),
    UNIQUE (pool_id,producer_id,event_id),
    UNIQUE (pool_id,request_key),
    CHECK (correction_of_request_key IS NULL OR correction_of_request_key <> request_key),
    FOREIGN KEY (pool_id,task_node_id,session_id) REFERENCES session_current_packs ON DELETE CASCADE,
    FOREIGN KEY (pool_id,task_node_id,session_id,accepted_pack_id)
        REFERENCES context_packs(pool_id,task_node_id,session_id,pack_id),
    FOREIGN KEY (pool_id,session_id,sequence_no,correction_of_request_key) REFERENCES closed_activity_attempts
);

CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON closed_activity_attempts
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
CREATE TRIGGER immutable_observation BEFORE DELETE OR UPDATE OF
    job_id,pool_id,task_node_id,session_id,sequence_no,producer_id,event_id,request_key,
    correction_of_request_key,payload_hash,payload,accepted_pack_id,queued_at ON operator_jobs
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
