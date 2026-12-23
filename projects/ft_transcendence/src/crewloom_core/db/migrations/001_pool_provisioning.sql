CREATE TABLE knowledge_pools (
    pool_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id VARCHAR(128) NOT NULL,
    project_id VARCHAR(128) NOT NULL,
    project_name TEXT NOT NULL,
    lifecycle TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (lifecycle IN ('ACTIVE','DELETING','DELETED')),
    pool_revision BIGINT NOT NULL DEFAULT 1 CHECK (pool_revision > 0),
    automation_policy JSONB NOT NULL,
    UNIQUE (org_id, project_id)
);

CREATE TABLE pool_controls (
    pool_id UUID PRIMARY KEY REFERENCES knowledge_pools,
    next_fence BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE event_delivery_counters (
    pool_id UUID PRIMARY KEY REFERENCES knowledge_pools,
    last_delivery_seq BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE actor_snapshots (
    pool_id UUID NOT NULL REFERENCES knowledge_pools,
    user_id VARCHAR(128) NOT NULL,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('GUEST','DEVELOPER','REVIEWER','ADMIN','OWNER')),
    domain_label TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    membership_revision BIGINT NOT NULL CHECK (membership_revision > 0),
    PRIMARY KEY (pool_id, user_id)
);

CREATE TABLE canvas_layout_versions (
    pool_id UUID PRIMARY KEY REFERENCES knowledge_pools,
    layout_revision BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE pool_policy_revisions (
    pool_id UUID NOT NULL REFERENCES knowledge_pools,
    revision BIGINT NOT NULL,
    policy JSONB NOT NULL,
    review_reuse TEXT NOT NULL CHECK (review_reuse IN ('NEVER','DISJOINT_PATHS')),
    actor_id TEXT NOT NULL,
    inherited_org_revision BIGINT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (pool_id, revision)
);

CREATE TABLE idempotency_records (
    scope_key TEXT NOT NULL, -- org for provisioning, otherwise pool
    principal TEXT NOT NULL,
    method TEXT NOT NULL,
    canonical_path TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    request_hash CHAR(64) NOT NULL,
    response_status INT,
    response_body JSONB,
    status TEXT NOT NULL DEFAULT 'IN_PROGRESS' CHECK (status IN ('IN_PROGRESS','COMPLETED','FAILED')),
    result_resource_id TEXT,
    completed_at TIMESTAMPTZ,
    full_response_expires_at TIMESTAMPTZ,
    minimal_record_expires_at TIMESTAMPTZ,
    CHECK ((status = 'IN_PROGRESS' AND completed_at IS NULL AND full_response_expires_at IS NULL
            AND minimal_record_expires_at IS NULL)
        OR (status <> 'IN_PROGRESS' AND completed_at IS NOT NULL AND full_response_expires_at IS NOT NULL
            AND minimal_record_expires_at IS NOT NULL
            AND full_response_expires_at >= completed_at + INTERVAL '720 hours'
            AND minimal_record_expires_at >= completed_at + INTERVAL '2160 hours'
            AND minimal_record_expires_at >= full_response_expires_at)),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (scope_key, principal, method, canonical_path, idempotency_key)
);

CREATE FUNCTION reject_fact_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'immutable fact table: %', TG_TABLE_NAME;
END;
$$;

CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON pool_policy_revisions
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
