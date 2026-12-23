-- Retain the response object's public identifier when its replay body is compacted.
CREATE FUNCTION idempotency_result_id(path text, body jsonb) RETURNS text
LANGUAGE sql IMMUTABLE STRICT AS $$
    SELECT CASE split_part(path, '/', 6)
        WHEN 'test-suites' THEN body->>'suite_version_id'
        WHEN 'verification-plans' THEN body->>'plan_id'
        WHEN 'verification-runs' THEN COALESCE(body->>'evidence_id', body->>'run_id')
        WHEN 'reviews' THEN COALESCE(body->>'comment_id', body->>'review_id')
        WHEN 'merge-operations' THEN COALESCE(body->>'recovery_id', body->>'operation_id',
            CASE WHEN split_part(path, '/', 8)='start' THEN split_part(path, '/', 7) END)
        WHEN 'recoveries' THEN body->>'recovery_id'
        WHEN 'policy' THEN split_part(path,'/',5)
        WHEN 'actors' THEN body#>>'{actor,user_id}'
        WHEN 'tasks' THEN COALESCE(body->>'change_id',body->>'task_node_id')
        WHEN 'planning-changes' THEN body->>'change_id'
        WHEN 'task-proposals' THEN body->>'proposal_id'
        WHEN 'milestones' THEN body->>'milestone_id'
        WHEN 'artifacts' THEN body->>'artifact_id'
        WHEN 'redaction-scans' THEN body->>'report_id'
        WHEN 'imports' THEN body->>'import_id'
        WHEN 'proposals' THEN body->>'proposal_id'
        WHEN 'nodes' THEN body->>'node_id'
        WHEN 'context-packs' THEN body->>'pack_id'
        WHEN 'repositories' THEN COALESCE(body->>'repository_id',
            CASE WHEN split_part(path, '/', 8)='probe-result' THEN split_part(path, '/', 7) END)
    END
$$;

-- Keep only the original authorization references needed after body compaction.
ALTER TABLE idempotency_records ADD COLUMN lookup_scope jsonb;
CREATE FUNCTION idempotency_lookup_scope(path text, body jsonb) RETURNS jsonb
LANGUAGE sql IMMUTABLE STRICT AS $$
    SELECT CASE split_part(path, '/', 6)
        WHEN 'tasks' THEN CASE
            WHEN body ? 'binding_node_ids' THEN jsonb_build_object(
                'task_node_id',body->'task_node_id','binding_node_ids',body->'binding_node_ids','state',body->'state')
            WHEN body ? 'goal_node_ids' THEN jsonb_build_object(
                'task_node_id',body->'task_node_id','goal_node_ids',body->'goal_node_ids','milestone_id',body->'milestone_id')
            END
        WHEN 'milestones' THEN jsonb_build_object('milestone_id',body->'milestone_id','goal_node_ids',body->'goal_node_ids')
        WHEN 'nodes' THEN jsonb_build_object('node_id',body->'node_id','revision',body->'revision')
        WHEN 'reviews' THEN CASE WHEN body ? 'comments' THEN jsonb_build_object(
            'review_id',body->'review_id',
            'latest_candidate_stamp',CASE WHEN body#>>'{latest_candidate_stamp,verification_id}' IS NOT NULL THEN jsonb_build_object('verification_id',body#>'{latest_candidate_stamp,verification_id}') END,
            'comments',(SELECT COALESCE(jsonb_agg(jsonb_build_object('comment_id',c->'comment_id')),'[]'::jsonb)
                        FROM jsonb_array_elements(body->'comments') c)) END
    END
$$;

UPDATE idempotency_records SET result_resource_id=core.idempotency_result_id(canonical_path,response_body)
WHERE result_resource_id IS NULL AND response_body IS NOT NULL AND canonical_path LIKE '/internal/v1/pools/%';

UPDATE idempotency_records SET lookup_scope=core.idempotency_lookup_scope(canonical_path,response_body)
WHERE response_body IS NOT NULL AND canonical_path LIKE '/internal/v1/pools/%';
UPDATE idempotency_records SET status='FAILED'
WHERE status='COMPLETED' AND response_status >= 400;

CREATE FUNCTION retain_idempotency_result_id() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.result_resource_id := COALESCE(NEW.result_resource_id,
        core.idempotency_result_id(NEW.canonical_path,NEW.response_body));
    NEW.lookup_scope := COALESCE(NEW.lookup_scope,
        core.idempotency_lookup_scope(NEW.canonical_path,NEW.response_body));
    RETURN NEW;
END;
$$;

CREATE TRIGGER retain_result_id BEFORE INSERT OR UPDATE OF response_body ON idempotency_records
FOR EACH ROW EXECUTE FUNCTION retain_idempotency_result_id();
