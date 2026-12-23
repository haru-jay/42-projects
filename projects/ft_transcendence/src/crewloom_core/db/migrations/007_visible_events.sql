CREATE TABLE visible_event_key (
    singleton BOOLEAN PRIMARY KEY CHECK (singleton),
    secret BYTEA NOT NULL CHECK (octet_length(secret) = 32)
);
INSERT INTO visible_event_key VALUES (TRUE, uuid_send(gen_random_uuid()) || uuid_send(gen_random_uuid()));

-- Marks the audience whose open resources/list cursors require a refresh.
-- These role thresholds never enter the user-visible protocol.
ALTER TABLE outbox_events ADD COLUMN previous_min_role TEXT;
ALTER TABLE outbox_events ADD COLUMN new_min_role TEXT;
CREATE INDEX outbox_pending_order ON outbox_events(pool_id, pool_revision, created_at, event_id)
    WHERE delivery_seq IS NULL;
