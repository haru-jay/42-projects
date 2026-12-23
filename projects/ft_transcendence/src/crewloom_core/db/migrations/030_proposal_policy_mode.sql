ALTER TABLE change_proposals ADD COLUMN effective_policy_mode text
    CHECK (effective_policy_mode IN ('AUTO','APPROVAL_REQUIRED','NOTIFY_ONLY'));

-- An old UPDATE_NODE could omit the target type. The type cannot change between revisions.
UPDATE change_proposals p SET node_type=n.node_type
FROM knowledge_nodes n
WHERE p.node_type IS NULL AND (p.pool_id,p.target_node_id)=(n.pool_id,n.node_id);

-- Status can change, including while waiting for a reservation. Only the policy
-- recorded at proposal time determines the original mode.
UPDATE change_proposals p
SET effective_policy_mode=r.policy ->> CASE WHEN p.node_type='CONTRACT'
    THEN 'module_contract_change' ELSE 'ai_spec_proposal' END
FROM pool_policy_revisions r
WHERE (p.pool_id,p.effective_policy_revision)=(r.pool_id,r.revision);

ALTER TABLE change_proposals ALTER COLUMN effective_policy_mode SET NOT NULL;
CREATE TRIGGER immutable_proposal_policy
    BEFORE UPDATE OF effective_policy_revision, effective_policy_mode ON change_proposals
    FOR EACH ROW WHEN (OLD.effective_policy_revision IS DISTINCT FROM NEW.effective_policy_revision
                       OR OLD.effective_policy_mode IS DISTINCT FROM NEW.effective_policy_mode)
    EXECUTE FUNCTION reject_fact_mutation();
