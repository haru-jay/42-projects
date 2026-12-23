-- Explicit shared imports capture the original requester's delegation before a
-- different reviewer (or the policy applier) approves the versioned copy.
CREATE TABLE shared_import_grants (
    proposal_id uuid PRIMARY KEY REFERENCES proposal_shared_sources,
    source_membership_revision bigint NOT NULL,
    destination_membership_revision bigint NOT NULL
);
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON shared_import_grants
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();

CREATE TABLE shared_update_subscriptions (
    destination_pool_id uuid NOT NULL,
    destination_node_id text NOT NULL,
    source_pool_id uuid NOT NULL,
    source_node_id text NOT NULL,
    grant_id uuid NOT NULL UNIQUE REFERENCES shared_import_grants,
    PRIMARY KEY (destination_pool_id,destination_node_id)
);
CREATE INDEX shared_update_source ON shared_update_subscriptions(source_pool_id,source_node_id);
CREATE TABLE shared_update_deliveries (
    delivery_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    grant_id uuid NOT NULL REFERENCES shared_import_grants,
    source_revision int NOT NULL,
    state text NOT NULL DEFAULT 'PENDING' CHECK (state IN ('PENDING','DELIVERED','SKIPPED')),
    available_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    attempts int NOT NULL DEFAULT 0,
    last_error text,
    proposal_id uuid REFERENCES change_proposals,
    UNIQUE (grant_id,source_revision)
);
CREATE INDEX shared_update_pending ON shared_update_deliveries(available_at,delivery_id) WHERE state='PENDING';

CREATE FUNCTION enqueue_shared_revision() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO core.shared_update_deliveries(grant_id,source_revision)
        SELECT grant_id,NEW.revision_number FROM core.shared_update_subscriptions
        WHERE source_pool_id=NEW.pool_id AND source_node_id=NEW.node_id
        ON CONFLICT DO NOTHING;
    RETURN NEW;
END;
$$;
CREATE TRIGGER share_approved_revision AFTER INSERT ON node_revisions
    FOR EACH ROW EXECUTE FUNCTION enqueue_shared_revision();

-- Recover only membership revisions known to have executed under the pool
-- lock BEFORE the original import began. Event created_at is transaction
-- start time and cannot establish that order for concurrent transactions.
-- Compacted evidence falls back to 1 and cannot renew an advanced delegation.
INSERT INTO shared_import_grants
SELECT p.proposal_id,
       coalesce((SELECT max((i.response_body->>'stored_revision')::bigint) FROM idempotency_records i
                 WHERE i.scope_key=l.source_pool_id::text AND i.method='POST'
                   AND i.canonical_path='/internal/v1/pools/'||l.source_pool_id||'/actors/sync'
                   AND i.status='COMPLETED' AND i.response_body#>>'{actor,user_id}'=p.proposer_principal
                   AND i.completed_at<=p.created_at),1),
       coalesce((SELECT max((i.response_body->>'stored_revision')::bigint) FROM idempotency_records i
                 WHERE i.scope_key=p.pool_id::text AND i.method='POST'
                   AND i.canonical_path='/internal/v1/pools/'||p.pool_id||'/actors/sync'
                   AND i.status='COMPLETED' AND i.response_body#>>'{actor,user_id}'=p.proposer_principal
                   AND i.completed_at<=p.created_at),1)
FROM proposal_shared_sources l JOIN change_proposals p USING(proposal_id);

INSERT INTO shared_update_subscriptions
SELECT DISTINCT ON (p.pool_id,p.target_node_id)
       p.pool_id,p.target_node_id,l.source_pool_id,l.source_node_id,p.proposal_id
FROM change_proposals p JOIN proposal_shared_sources l USING(proposal_id)
JOIN org_shared_links approved ON (approved.destination_pool_id,approved.destination_node_id,approved.destination_revision)
                              =(p.pool_id,p.target_node_id,p.resulting_revision)
WHERE p.status='APPROVED'
ORDER BY p.pool_id,p.target_node_id,p.resulting_revision;

INSERT INTO shared_update_deliveries(grant_id,source_revision)
SELECT sub.grant_id,src.current_revision FROM shared_update_subscriptions sub
JOIN knowledge_nodes src ON (src.pool_id,src.node_id)=(sub.source_pool_id,sub.source_node_id)
WHERE src.current_revision>(SELECT max(l.source_revision) FROM org_shared_links l
    WHERE l.destination_pool_id=sub.destination_pool_id AND l.destination_node_id=sub.destination_node_id);
