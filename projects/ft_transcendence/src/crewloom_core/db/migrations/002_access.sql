CREATE TABLE repositories (
    repository_id VARCHAR(128) PRIMARY KEY,
    pool_id UUID NOT NULL REFERENCES knowledge_pools,
    connector_id TEXT NOT NULL,
    remote_reference TEXT NOT NULL,
    credential_reference TEXT NOT NULL,
    default_branch TEXT NOT NULL,
    capabilities JSONB NOT NULL,
    state TEXT NOT NULL DEFAULT 'CONNECTING',
    object_format TEXT CHECK (object_format IN ('sha1','sha256')), -- unknown until probe succeeds
    last_error TEXT,
    initial_probe_requires_head BOOLEAN NOT NULL DEFAULT FALSE,
    initial_expected_head_sha VARCHAR(64),
    last_observed_head_sha VARCHAR(64),
    UNIQUE (pool_id, repository_id)
);

CREATE TABLE outbox_events (
    event_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pool_id UUID NOT NULL REFERENCES knowledge_pools,
    pool_revision BIGINT NOT NULL CHECK (pool_revision > 0),
    event_type TEXT NOT NULL,
    payload JSONB NOT NULL, -- EventData union; server validates discriminator and fields
    delivery_seq BIGINT CHECK (delivery_seq > 0), -- assigned ONLY after source transaction commits
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (pool_id, delivery_seq)
);

CREATE TABLE artifact_catalog (
    artifact_id TEXT PRIMARY KEY,
    pool_id UUID NOT NULL REFERENCES knowledge_pools,
    content_digest CHAR(64) NOT NULL,
    storage_reference TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('SOURCE','CANDIDATE','TEST_LOG','EVIDENCE','SANITIZED')),
    repository_id VARCHAR(128),
    commit_sha VARCHAR(64),
    redaction_state TEXT NOT NULL CHECK (redaction_state IN ('PENDING','CLEAN','REDACTED','QUARANTINED')),
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (pool_id, repository_id) REFERENCES repositories(pool_id, repository_id)
);

CREATE TABLE redaction_reports (
    report_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    artifact_id TEXT NOT NULL REFERENCES artifact_catalog,
    report JSONB NOT NULL, -- never includes raw secret matches
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
