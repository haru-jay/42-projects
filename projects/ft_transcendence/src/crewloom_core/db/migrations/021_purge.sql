-- Only the schema owner executes the body of the two privileged entry points.
-- The runtime cannot write receipts with SQL, set a shorter hold, or edit a tombstone.
ALTER TABLE pool_deletions ADD COLUMN purged_by text, ADD COLUMN purged_at timestamptz;

CREATE FUNCTION protect_deletion_record() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, core, pg_temp AS $$
BEGIN
    IF current_user = pg_get_userbyid((SELECT relowner FROM pg_class WHERE oid=TG_RELID)) THEN
        IF TG_OP='DELETE' THEN RETURN OLD; END IF;
        RETURN NEW;
    END IF;
    IF TG_OP='DELETE' THEN RAISE insufficient_privilege; END IF;
    IF TG_TABLE_NAME='knowledge_pools' THEN
        IF NEW.lifecycle='DELETED' OR (TG_OP='UPDATE' AND
            (OLD.lifecycle='DELETED' OR (OLD.lifecycle='DELETING' AND NEW.lifecycle<>'DELETING')
             OR (OLD.org_id,OLD.project_id,OLD.pool_id) IS DISTINCT FROM (NEW.org_id,NEW.project_id,NEW.pool_id))) THEN
            RAISE insufficient_privilege;
        END IF;
        RETURN NEW;
    END IF;
    IF TG_OP='INSERT' THEN
        IF NEW.state NOT IN ('REQUESTED','DRAINING','WAITING_RECOVERY') OR NEW.external_evidence<>'{}'
           OR NEW.retain_until IS NOT NULL OR NEW.purged_at IS NOT NULL OR NEW.purged_by IS NOT NULL THEN
            RAISE insufficient_privilege;
        END IF;
        NEW.created_at := clock_timestamp();
    ELSIF NEW.state='DELETED' OR OLD.state='DELETED' OR
        (NEW.pool_id,NEW.deletion_id,NEW.created_at,NEW.retention_days,NEW.external_evidence,NEW.purged_by,NEW.purged_at)
        IS DISTINCT FROM
        (OLD.pool_id,OLD.deletion_id,OLD.created_at,OLD.retention_days,OLD.external_evidence,OLD.purged_by,OLD.purged_at)
        OR (OLD.retain_until IS NOT NULL AND NEW.retain_until IS DISTINCT FROM OLD.retain_until)
        OR (NEW.retain_until IS NOT NULL AND (NEW.retain_until >=
            (NEW.external_evidence#>>'{DRAINED,received_at}')::timestamptz + interval '24 hours'*NEW.retention_days) IS NOT TRUE) THEN
        RAISE insufficient_privilege;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER protect_deletion BEFORE INSERT OR UPDATE OR DELETE ON pool_deletions
FOR EACH ROW EXECUTE FUNCTION protect_deletion_record();
CREATE TRIGGER protect_tombstone BEFORE INSERT OR UPDATE OR DELETE ON knowledge_pools
FOR EACH ROW EXECUTE FUNCTION protect_deletion_record();

-- Claim completion during provisioning is the only application UPDATE on an idempotency row.
-- Actor writes insert their replay result atomically and the purger owns compaction at deletion.
CREATE FUNCTION protect_idempotency_update() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, core, pg_temp AS $$
BEGIN
    IF current_user<>pg_get_userbyid((SELECT relowner FROM pg_class WHERE oid=TG_RELID))
        AND NOT (OLD.status='IN_PROGRESS' AND NEW.status='COMPLETED' AND OLD.principal='provisioning'
                 AND OLD.method='POST' AND OLD.canonical_path='/internal/v1/pools') THEN
        RAISE insufficient_privilege;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER protect_replay BEFORE UPDATE ON idempotency_records
FOR EACH ROW EXECUTE FUNCTION protect_idempotency_update();

CREATE FUNCTION record_deletion_receipt(p_pool uuid, p_deletion uuid, p_stage text, p_receipt text,
                                       p_principal text, p_observed timestamptz) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, core, pg_temp AS $$
DECLARE
    d core.pool_deletions%ROWTYPE;
    lifecycle_now text;
    prior jsonb;
    received timestamptz;
BEGIN
    SELECT lifecycle INTO lifecycle_now FROM core.knowledge_pools WHERE pool_id=p_pool FOR UPDATE;
    SELECT * INTO d FROM core.pool_deletions WHERE pool_id=p_pool AND deletion_id=p_deletion FOR UPDATE;
    IF NOT FOUND THEN RAISE no_data_found; END IF;
    IF p_stage IS NULL OR p_stage NOT IN ('DRAINED','ARTIFACTS_PURGED') OR nullif(trim(p_receipt),'') IS NULL
        OR nullif(trim(p_principal),'') IS NULL OR p_observed IS NULL THEN
        RAISE check_violation;
    END IF;
    prior := d.external_evidence->p_stage;
    IF prior IS NOT NULL THEN
        IF prior->>'receipt_id'=p_receipt AND prior->>'principal'=p_principal
            AND (prior->>'observed_at')::timestamptz=p_observed THEN RETURN false; END IF;
        RAISE check_violation;
    END IF;
    IF EXISTS (SELECT FROM jsonb_each(d.external_evidence) e WHERE e.value->>'receipt_id'=p_receipt) THEN
        RAISE check_violation;
    END IF;
    received := clock_timestamp();
    IF lifecycle_now<>'DELETING' OR p_observed NOT BETWEEN d.created_at AND received
        OR (p_stage='DRAINED' AND d.state NOT IN ('DRAINING','WAITING_RECOVERY'))
        OR (p_stage='ARTIFACTS_PURGED' AND (d.state<>'PURGING' OR d.retain_until IS NULL
            OR p_observed<d.retain_until OR NOT (d.external_evidence ? 'DRAINED'))) THEN
        RAISE object_not_in_prerequisite_state;
    END IF;
    UPDATE core.pool_deletions SET external_evidence=external_evidence||jsonb_build_object(p_stage,
        jsonb_build_object('receipt_id',p_receipt,'principal',p_principal,
                           'observed_at',p_observed,'received_at',received)), updated_at=received
        WHERE deletion_id=p_deletion;
    RETURN true;
END;
$$;
REVOKE ALL ON FUNCTION record_deletion_receipt(uuid,uuid,text,text,text,timestamptz) FROM PUBLIC;

CREATE OR REPLACE FUNCTION reject_fact_mutation() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, core, pg_temp AS $$
BEGIN
    -- A custom setting alone conveys no authority; normal DML always runs as a non-owner.
    IF TG_OP='DELETE' AND current_setting('crewloom.purging',true)='on'
        AND current_user=pg_get_userbyid((SELECT relowner FROM pg_class WHERE oid=TG_RELID)) THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'immutable fact table: %', TG_TABLE_NAME;
END;
$$;

-- A revalidation run can point back to its earlier review, which itself requires a run.
ALTER TABLE verification_runs ALTER CONSTRAINT revalidate_review_same_task DEFERRABLE INITIALLY IMMEDIATE;

-- Interactive model queries hold this lock across their snapshot and external calls.
-- The two-int advisory namespace is disjoint from bigint locks used by migrations.
CREATE FUNCTION pool_content_lock(p_pool uuid, exclusive boolean) RETURNS boolean
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    key bigint := hashtextextended('crewloom.core.pool-content/'||p_pool::text,0);
    high integer := (key >> 32)::integer;
    low integer := key::bit(32)::integer;
BEGIN
    IF exclusive THEN RETURN pg_try_advisory_xact_lock(high,low); END IF;
    PERFORM pg_advisory_xact_lock_shared(high,low);
    RETURN true;
END;
$$;

CREATE FUNCTION purge_ready(d core.pool_deletions) RETURNS boolean
LANGUAGE sql SET search_path = pg_catalog, core, pg_temp AS $$
    SELECT (d.state='PURGING' AND d.retain_until<=clock_timestamp()
        AND drain ?& ARRAY['principal','receipt_id','observed_at','received_at']
        AND artifacts ?& ARRAY['principal','receipt_id','observed_at','received_at']
        AND (drain->>'received_at')::timestamptz + interval '24 hours'*d.retention_days <= d.retain_until
        AND (artifacts->>'observed_at')::timestamptz >= d.retain_until
        AND (artifacts->>'received_at')::timestamptz >= (artifacts->>'observed_at')::timestamptz
        AND NOT EXISTS (SELECT FROM core.verification_runs WHERE pool_id=d.pool_id AND state NOT IN ('COMPLETED','FAILED','CANCELLED'))
        AND NOT EXISTS (SELECT FROM core.merge_operations WHERE pool_id=d.pool_id AND state NOT IN ('COMMITTED','ABORTED'))
        AND NOT EXISTS (SELECT FROM core.recovery_requests r JOIN core.merge_operations m USING(operation_id)
                        WHERE m.pool_id=d.pool_id AND r.state NOT IN ('RESOLVED','FAILED'))
        AND NOT EXISTS (SELECT FROM core.derived_jobs WHERE pool_id=d.pool_id AND state NOT IN ('READY','FAILED','REJECTED','NOTIFIED'))) IS TRUE
    FROM (VALUES (d.external_evidence->'DRAINED', d.external_evidence->'ARTIFACTS_PURGED')) AS receipts(drain,artifacts);
$$;
REVOKE ALL ON FUNCTION purge_ready(core.pool_deletions) FROM PUBLIC;

CREATE FUNCTION purge_pool(p_pool uuid, p_deletion uuid) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, core, pg_temp AS $$
DECLARE
    lifecycle_now text;
    p_org text;
    deletion core.pool_deletions%ROWTYPE;
    previous_setting text := current_setting('crewloom.purging',true);
BEGIN
    SELECT lifecycle,org_id INTO lifecycle_now,p_org FROM core.knowledge_pools WHERE pool_id=p_pool FOR UPDATE;
    SELECT * INTO deletion FROM core.pool_deletions WHERE pool_id=p_pool AND deletion_id=p_deletion FOR UPDATE;
    IF NOT FOUND THEN RETURN 'NOT_FOUND'; END IF;
    IF lifecycle_now='DELETED' AND deletion.state='DELETED' THEN RETURN 'DELETED'; END IF;
    IF lifecycle_now<>'DELETING' OR NOT core.purge_ready(deletion) OR NOT core.pool_content_lock(p_pool,true) THEN
        RETURN 'NOT_READY';
    END IF;
    BEGIN
        PERFORM set_config('crewloom.purging','on',true);
        SET CONSTRAINTS core.revalidate_review_same_task, core.current_revision_exists,
            core.current_requirements_exist, core.current_planning_exists DEFERRED;

        DELETE FROM core.review_explanations e USING core.review_explanation_requests r
            WHERE e.explanation_id=r.explanation_id AND r.pool_id=p_pool;
        DELETE FROM core.review_explanation_requests WHERE pool_id=p_pool;
        DELETE FROM core.derived_jobs WHERE pool_id=p_pool;
        DELETE FROM core.node_search_documents WHERE pool_id=p_pool;
        DELETE FROM core.rag_configuration_revisions WHERE pool_id=p_pool;
        DELETE FROM core.node_layouts WHERE pool_id=p_pool;

        -- Subscriptions are live. Approved revisions and source snapshots belong to their destination.
        DELETE FROM core.shared_update_deliveries delivery USING core.change_proposals p
            WHERE delivery.grant_id=p.proposal_id AND p.pool_id=p_pool;
        DELETE FROM core.shared_update_subscriptions WHERE destination_pool_id=p_pool OR source_pool_id=p_pool;
        DELETE FROM core.shared_import_grants g USING core.change_proposals p WHERE g.proposal_id=p.proposal_id AND p.pool_id=p_pool;
        DELETE FROM core.proposal_shared_sources s USING core.change_proposals p WHERE s.proposal_id=p.proposal_id AND p.pool_id=p_pool;
        DELETE FROM core.org_shared_links WHERE destination_pool_id=p_pool;
        DELETE FROM core.change_proposals WHERE pool_id=p_pool;
        DELETE FROM core.knowledge_imports WHERE pool_id=p_pool;

        DELETE FROM core.recovery_evidence e USING core.recovery_requests r,core.merge_operations m
            WHERE e.recovery_id=r.recovery_id AND r.operation_id=m.operation_id AND m.pool_id=p_pool;
        DELETE FROM core.recovery_requests r USING core.merge_operations m WHERE r.operation_id=m.operation_id AND m.pool_id=p_pool;
        DELETE FROM core.connector_receipts c USING core.merge_operations m WHERE c.operation_id=m.operation_id AND m.pool_id=p_pool;
        DELETE FROM core.merge_operation_bindings WHERE pool_id=p_pool;
        DELETE FROM core.merge_operations WHERE pool_id=p_pool;

        DELETE FROM core.review_decisions d USING core.review_packages r WHERE d.review_id=r.review_id AND r.pool_id=p_pool;
        DELETE FROM core.review_comments c USING core.review_packages r WHERE c.review_id=r.review_id AND r.pool_id=p_pool;
        DELETE FROM core.review_packages WHERE pool_id=p_pool;
        DELETE FROM core.verification_records WHERE pool_id=p_pool;
        DELETE FROM core.verification_results t USING core.verification_runs r WHERE t.run_id=r.run_id AND r.pool_id=p_pool;
        DELETE FROM core.manual_evidence e USING core.verification_runs r WHERE e.run_id=r.run_id AND r.pool_id=p_pool;
        UPDATE core.tasks SET active_run_id=NULL WHERE pool_id=p_pool AND active_run_id IS NOT NULL;
        DELETE FROM core.verification_runs WHERE pool_id=p_pool;
        DELETE FROM core.verification_plan_decisions d USING core.verification_plans p WHERE d.plan_id=p.plan_id AND p.pool_id=p_pool;
        DELETE FROM core.verification_plan_checks WHERE pool_id=p_pool;
        DELETE FROM core.task_approved_plans WHERE pool_id=p_pool;
        DELETE FROM core.verification_plans WHERE pool_id=p_pool;
        DELETE FROM core.test_suite_decisions d USING core.test_suite_versions s WHERE d.suite_version_id=s.suite_version_id AND s.pool_id=p_pool;
        DELETE FROM core.test_suite_versions WHERE pool_id=p_pool;

        DELETE FROM core.session_current_packs WHERE pool_id=p_pool;
        DELETE FROM core.context_pack_items WHERE pool_id=p_pool;
        DELETE FROM core.context_packs WHERE pool_id=p_pool;
        DELETE FROM core.task_content_sources WHERE pool_id=p_pool;
        DELETE FROM core.planning_changes WHERE pool_id=p_pool;
        DELETE FROM core.task_creation_proposals WHERE pool_id=p_pool;
        DELETE FROM core.task_requirement_items WHERE pool_id=p_pool;
        DELETE FROM core.task_requirement_revisions WHERE pool_id=p_pool;
        DELETE FROM core.task_planning_revisions WHERE pool_id=p_pool;
        DELETE FROM core.milestones WHERE pool_id=p_pool;
        DELETE FROM core.tasks WHERE pool_id=p_pool;

        DELETE FROM core.node_revisions WHERE pool_id=p_pool;
        DELETE FROM core.knowledge_nodes WHERE pool_id=p_pool;
        DELETE FROM core.artifact_documents d USING core.artifact_catalog a WHERE d.artifact_id=a.artifact_id AND a.pool_id=p_pool;
        DELETE FROM core.redaction_reports r USING core.artifact_catalog a WHERE r.artifact_id=a.artifact_id AND a.pool_id=p_pool;
        DELETE FROM core.artifact_catalog WHERE pool_id=p_pool;
        DELETE FROM core.repositories WHERE pool_id=p_pool;
        DELETE FROM core.pool_controls WHERE pool_id=p_pool;
        DELETE FROM core.event_delivery_counters WHERE pool_id=p_pool;
        DELETE FROM core.canvas_layout_versions WHERE pool_id=p_pool;
        DELETE FROM core.pool_policy_revisions WHERE pool_id=p_pool;
        DELETE FROM core.actor_snapshots WHERE pool_id=p_pool;
        DELETE FROM core.outbox_events WHERE pool_id=p_pool;
        -- The provisioning namespace uses org_id, which can itself be a pool-shaped UUID.
        DELETE FROM core.idempotency_records WHERE
            (scope_key=p_org AND principal='provisioning' AND method='POST'
             AND canonical_path='/internal/v1/pools' AND result_resource_id=p_pool::text)
            OR (scope_key=p_pool::text AND canonical_path<>'/internal/v1/pools' AND
                (method='POST' AND canonical_path='/internal/v1/pools/'||p_pool||'/deletions'
                 AND status='COMPLETED' AND result_resource_id=p_deletion::text) IS NOT TRUE);
        UPDATE core.idempotency_records SET principal='provisioning',response_body=NULL,lookup_scope=NULL
            WHERE scope_key=p_pool::text AND method='POST' AND canonical_path='/internal/v1/pools/'||p_pool||'/deletions'
              AND result_resource_id=p_deletion::text;

        -- Check even a future deferred dependency before committing the terminal state.
        SET CONSTRAINTS ALL IMMEDIATE;
        UPDATE core.knowledge_pools SET project_name='',automation_policy='{}',lifecycle='DELETED',
            pool_revision=pool_revision+1 WHERE pool_id=p_pool;
        UPDATE core.pool_deletions SET state='DELETED',reason='',requested_by='',last_error=NULL,
            purged_at=clock_timestamp(),purged_by=session_user,updated_at=clock_timestamp()
            WHERE deletion_id=p_deletion;
        PERFORM set_config('crewloom.purging',coalesce(previous_setting,''),true);
    EXCEPTION WHEN OTHERS THEN
        -- PostgreSQL rolled back the protected subtransaction, including its temporary fact override.
        UPDATE core.pool_deletions SET state='FAILED',last_error='PURGE_FAILED:'||SQLSTATE,updated_at=clock_timestamp()
            WHERE deletion_id=p_deletion;
        RETURN 'FAILED';
    END;
    RETURN 'DELETED';
END;
$$;
REVOKE ALL ON FUNCTION purge_pool(uuid,uuid) FROM PUBLIC;

CREATE FUNCTION purge_next_pool() RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, core, pg_temp AS $$
DECLARE
    target record;
BEGIN
    FOR target IN SELECT p.pool_id,d.deletion_id FROM core.pool_deletions d
        JOIN core.knowledge_pools p USING(pool_id) WHERE p.lifecycle='DELETING'
        AND d.state='PURGING' AND core.purge_ready(d) ORDER BY d.retain_until,d.deletion_id
        FOR UPDATE OF p SKIP LOCKED LOOP
        IF core.pool_content_lock(target.pool_id,true) THEN
            RETURN core.purge_pool(target.pool_id,target.deletion_id);
        END IF;
    END LOOP;
    RETURN 'IDLE';
END;
$$;
REVOKE ALL ON FUNCTION purge_next_pool() FROM PUBLIC;
