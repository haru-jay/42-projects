CREATE TABLE pool_deletions (
    deletion_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pool_id UUID NOT NULL UNIQUE REFERENCES knowledge_pools,
    state TEXT NOT NULL CHECK (state IN (
        'REQUESTED','DRAINING','WAITING_RECOVERY','RETENTION','PURGING','DELETED','FAILED'
    )),
    retention_days INTEGER NOT NULL CHECK (retention_days >= 0),
    retain_until TIMESTAMPTZ,
    external_evidence JSONB NOT NULL DEFAULT '{}',
    requested_by TEXT NOT NULL,
    reason TEXT NOT NULL,
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (isfinite(created_at + retention_days * interval '24 hours')),
    CHECK (state NOT IN ('RETENTION','PURGING','DELETED') OR retain_until IS NOT NULL)
);

-- A source commit may race deletion of its destination. Keep the subscription
-- locked until its delivery is visible to the transaction closing that subscription.
CREATE OR REPLACE FUNCTION enqueue_shared_revision() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO core.shared_update_deliveries(grant_id,source_revision)
        SELECT grant_id,NEW.revision_number FROM core.shared_update_subscriptions
        WHERE source_pool_id=NEW.pool_id AND source_node_id=NEW.node_id
        ORDER BY destination_pool_id,destination_node_id FOR KEY SHARE
        ON CONFLICT DO NOTHING;
    RETURN NEW;
END;
$$;
