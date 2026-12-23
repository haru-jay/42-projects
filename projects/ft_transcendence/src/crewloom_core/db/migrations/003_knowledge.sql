CREATE TABLE knowledge_nodes (
    pool_id UUID NOT NULL REFERENCES knowledge_pools,
    node_id VARCHAR(128) NOT NULL,
    node_type TEXT NOT NULL CHECK (node_type IN
        ('PRD','REQ','FEATURE','CONTRACT','USERFLOW','ADR','TASK','CODE_ENTITY')),
    current_revision INT NOT NULL CHECK (current_revision > 0),
    min_role TEXT NOT NULL CHECK (min_role IN ('GUEST','DEVELOPER','REVIEWER','ADMIN','OWNER')),
    archive_reason TEXT,
    archived_by VARCHAR(128),
    archived BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (pool_id, node_id)
);
CREATE TABLE node_revisions (
    revision_id UUID NOT NULL UNIQUE DEFAULT gen_random_uuid(),
    pool_id UUID NOT NULL,
    node_id VARCHAR(128) NOT NULL,
    revision_number INT NOT NULL CHECK (revision_number > 0),
    content JSONB NOT NULL, -- KnowledgeContent: title/body/contract/flow/checks/relations
    change_reason TEXT NOT NULL,
    created_by VARCHAR(128) NOT NULL,
    author_snapshot JSONB NOT NULL,
    approved_by VARCHAR(128) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (pool_id, node_id, revision_number),
    FOREIGN KEY (pool_id, node_id) REFERENCES knowledge_nodes,
    UNIQUE (pool_id, revision_id)
);
ALTER TABLE knowledge_nodes ADD CONSTRAINT current_revision_exists
    FOREIGN KEY (pool_id, node_id, current_revision)
    REFERENCES node_revisions(pool_id, node_id, revision_number)
    DEFERRABLE INITIALLY DEFERRED;

CREATE TABLE change_proposals (
    proposal_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pool_id UUID NOT NULL REFERENCES knowledge_pools,
    operation TEXT NOT NULL CHECK (operation IN ('CREATE_NODE','UPDATE_NODE')),
    target_node_id VARCHAR(128) NOT NULL, -- may not exist until CREATE_NODE is applied
    node_type TEXT,
    base_revision INT,
    proposed_content JSONB NOT NULL,
    min_role TEXT NOT NULL CHECK (min_role IN ('GUEST','DEVELOPER','REVIEWER','ADMIN','OWNER')),
    source_node_ids JSONB NOT NULL DEFAULT '[]', -- core-derived provenance, same pool
    change_reason TEXT NOT NULL,
    proposer_principal TEXT NOT NULL,
    effective_policy_revision BIGINT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING','WAITING_INTEGRATION','APPROVED','REJECTED','CONFLICT','NOTIFIED')),
    resulting_revision INT,
    resolved_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at TIMESTAMPTZ,
    review_comment TEXT,
    operator_job_id UUID,
    operator_proposal_key CHAR(64), -- hash(operation, target node, base revision), within a job
    UNIQUE (operator_job_id, operator_proposal_key),
    CHECK ((operator_job_id IS NULL) = (operator_proposal_key IS NULL)),
    CHECK ((operation='CREATE_NODE' AND base_revision IS NULL AND node_type IS NOT NULL)
        OR (operation='UPDATE_NODE' AND base_revision > 0)),
    FOREIGN KEY (pool_id, target_node_id, base_revision)
        REFERENCES node_revisions(pool_id, node_id, revision_number),
    FOREIGN KEY (pool_id, target_node_id, resulting_revision)
        REFERENCES node_revisions(pool_id, node_id, revision_number)
);

CREATE TABLE knowledge_imports (
    import_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pool_id UUID NOT NULL REFERENCES knowledge_pools,
    requested_node_prefix VARCHAR(128) NOT NULL,
    created_by VARCHAR(128) NOT NULL,
    source_kind TEXT NOT NULL,
    source_reference TEXT NOT NULL,
    source_revision TEXT NOT NULL,
    source_commit_sha VARCHAR(64),
    file_results JSONB NOT NULL DEFAULT '[]',
    file_min_roles JSONB NOT NULL DEFAULT '{}',
    redaction_report_id UUID,
    state TEXT NOT NULL,
    proposal_ids JSONB NOT NULL DEFAULT '[]'
);
CREATE TABLE org_shared_links (
    destination_pool_id UUID NOT NULL,
    destination_node_id VARCHAR(128) NOT NULL,
    destination_revision INT NOT NULL CHECK (destination_revision > 0),
    source_pool_id UUID NOT NULL,
    source_node_id VARCHAR(128) NOT NULL,
    source_revision INT NOT NULL,
    source_title TEXT NOT NULL,
    source_content_hash CHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (destination_pool_id, destination_node_id, destination_revision),
    FOREIGN KEY (destination_pool_id, destination_node_id, destination_revision)
        REFERENCES node_revisions(pool_id, node_id, revision_number)
    -- Source identity is historical provenance, not a live cross-pool FK.
    -- Import validates source permission/revision under the source pool lock.
);

-- Pending cross-pool proposals retain the precise source used at intake. Source
-- identities are snapshots and survive source-pool retention and deletion.
CREATE TABLE proposal_shared_sources (
    proposal_id UUID PRIMARY KEY REFERENCES change_proposals,
    source_pool_id UUID NOT NULL,
    source_node_id VARCHAR(128) NOT NULL,
    source_revision INT NOT NULL CHECK (source_revision > 0),
    source_title TEXT NOT NULL,
    source_content_hash CHAR(64) NOT NULL
);

CREATE INDEX proposal_pool_order ON change_proposals(pool_id, created_at DESC, proposal_id);
CREATE INDEX knowledge_node_visibility ON knowledge_nodes(pool_id, archived, min_role);
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON node_revisions
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON org_shared_links
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON proposal_shared_sources
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
