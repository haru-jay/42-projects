CREATE TABLE context_packs (
    pack_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pool_id UUID NOT NULL,
    task_node_id VARCHAR(128) NOT NULL,
    session_id VARCHAR(128),
    pack_purpose TEXT NOT NULL CHECK (pack_purpose IN ('DEVELOPMENT','SUBMISSION','ANALYSIS')),
    actor_user_id VARCHAR(128) NOT NULL,
    supersedes_pack_id UUID,
    requirements_revision INT NOT NULL,
    requirements_state TEXT NOT NULL CHECK (requirements_state IN ('DRAFT','APPROVED')),
    binding_manifest_hash CHAR(64) NOT NULL,
    content_hash CHAR(64) NOT NULL,
    manifest JSONB NOT NULL,
    reference_node_ids TEXT[] NOT NULL,
    compiled_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_xid XID8 NOT NULL DEFAULT pg_current_xact_id(),
    CHECK (session_id IS NOT NULL OR (pack_purpose <> 'DEVELOPMENT' AND supersedes_pack_id IS NULL)),
    CHECK (supersedes_pack_id IS NULL OR supersedes_pack_id <> pack_id),
    UNIQUE (pool_id, task_node_id, pack_id),
    UNIQUE (pool_id, task_node_id, session_id, pack_id),
    UNIQUE (pool_id, task_node_id, session_id, actor_user_id, pack_purpose, pack_id),
    FOREIGN KEY (pool_id, task_node_id, requirements_revision) REFERENCES task_requirement_revisions,
    FOREIGN KEY (pool_id, actor_user_id) REFERENCES actor_snapshots,
    FOREIGN KEY (pool_id, task_node_id, session_id, actor_user_id, pack_purpose, supersedes_pack_id)
        REFERENCES context_packs(pool_id, task_node_id, session_id, actor_user_id, pack_purpose, pack_id)
);

CREATE TABLE session_current_packs (
    pool_id UUID NOT NULL,
    task_node_id VARCHAR(128) NOT NULL,
    session_id VARCHAR(128) NOT NULL,
    actor_user_id VARCHAR(128) NOT NULL,
    pack_purpose TEXT NOT NULL DEFAULT 'DEVELOPMENT' CHECK (pack_purpose = 'DEVELOPMENT'),
    pack_id UUID NOT NULL,
    PRIMARY KEY (pool_id, task_node_id, session_id),
    FOREIGN KEY (pool_id, task_node_id, session_id, actor_user_id, pack_purpose, pack_id)
        REFERENCES context_packs(pool_id, task_node_id, session_id, actor_user_id, pack_purpose, pack_id)
);

CREATE TABLE context_pack_items (
    pool_id UUID NOT NULL,
    task_node_id VARCHAR(128) NOT NULL,
    pack_id UUID NOT NULL,
    node_id VARCHAR(128) NOT NULL,
    locked_revision INT NOT NULL,
    binding BOOLEAN NOT NULL,
    inclusion_reason TEXT NOT NULL,
    snapshot JSONB NOT NULL,
    PRIMARY KEY (pool_id, pack_id, node_id),
    FOREIGN KEY (pool_id, task_node_id, pack_id) REFERENCES context_packs(pool_id, task_node_id, pack_id),
    FOREIGN KEY (pool_id, node_id, locked_revision) REFERENCES node_revisions(pool_id, node_id, revision_number),
    CHECK ((snapshot->>'node_id' = node_id
        AND (snapshot->>'locked_revision')::integer = locked_revision
        AND (snapshot->>'binding')::boolean = binding
        AND snapshot->>'inclusion_reason' = inclusion_reason) IS TRUE)
);
CREATE INDEX pack_reverse_lookup ON context_pack_items(pool_id, node_id, binding);

CREATE TRIGGER pack_creation_xid BEFORE INSERT ON context_packs
    FOR EACH ROW EXECUTE FUNCTION stamp_creation_transaction();
CREATE FUNCTION require_pack_creation_transaction() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM core.context_packs
        WHERE pool_id = NEW.pool_id AND task_node_id = NEW.task_node_id
            AND pack_id = NEW.pack_id AND created_xid = pg_current_xact_id()
    ) THEN
        RAISE EXCEPTION 'cannot append to a sealed context pack';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER pack_item_creation_tx BEFORE INSERT ON context_pack_items
    FOR EACH ROW EXECUTE FUNCTION require_pack_creation_transaction();
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON context_packs
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON context_pack_items
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
