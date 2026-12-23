-- Roles are provisioned by the DBA, never by the migration or API login.
-- Coordinator transactions also read/update the ordinary drain state under the pool lock.
DO $grants$
BEGIN
    IF EXISTS (
        SELECT FROM pg_roles r WHERE r.rolname IN ('crewloom_app','crewloom_deletion_coordinator','crewloom_purger')
          AND (r.rolsuper OR r.rolcreaterole OR pg_has_role(r.oid,current_user,'MEMBER') OR EXISTS (
              SELECT FROM pg_roles other WHERE other.rolname IN ('crewloom_app','crewloom_deletion_coordinator','crewloom_purger')
                AND other.oid<>r.oid AND pg_has_role(r.oid,other.oid,'MEMBER')))
    ) THEN
        RAISE EXCEPTION 'Application, coordinator and purger roles must be distinct unprivileged roles, separate from the migration owner';
    END IF;
    IF to_regrole('crewloom_app') IS NOT NULL THEN
        REVOKE CREATE ON SCHEMA core FROM crewloom_app;
        REVOKE TRUNCATE,TRIGGER,REFERENCES,DELETE ON ALL TABLES IN SCHEMA core FROM crewloom_app;
        GRANT USAGE ON SCHEMA core TO crewloom_app;
        REVOKE UPDATE ON core.operator_jobs,core.closed_activity_attempts FROM crewloom_app;
        GRANT SELECT,INSERT ON core.operator_jobs,core.closed_activity_attempts TO crewloom_app;
        GRANT SELECT,INSERT,UPDATE ON
            core.knowledge_pools,core.pool_controls,core.event_delivery_counters,core.actor_snapshots,
            core.canvas_layout_versions,core.pool_policy_revisions,core.idempotency_records,core.repositories,
            core.outbox_events,core.artifact_catalog,core.redaction_reports,core.knowledge_nodes,core.node_revisions,
            core.change_proposals,core.knowledge_imports,core.org_shared_links,core.proposal_shared_sources,
            core.tasks,core.task_requirement_revisions,core.task_requirement_items,core.milestones,
            core.task_planning_revisions,core.planning_changes,core.task_creation_proposals,core.context_packs,
            core.session_current_packs,core.context_pack_items,core.artifact_documents,core.task_content_sources,
            core.test_suite_versions,core.test_suite_decisions,core.verification_plans,core.task_approved_plans,
            core.verification_plan_checks,core.verification_plan_decisions,core.verification_runs,core.verification_results,
            core.manual_evidence,core.verification_records,core.review_packages,core.review_decisions,core.review_comments,
            core.merge_operations,core.merge_operation_bindings,core.recovery_requests,core.recovery_evidence,
            core.connector_receipts,core.derived_jobs,core.rag_configuration_revisions,core.node_search_documents,
            core.review_explanation_requests,core.review_explanations,core.node_layouts,core.shared_import_grants,
            core.shared_update_subscriptions,core.shared_update_deliveries,core.pool_deletions TO crewloom_app;
        GRANT SELECT ON core.service_pool_assignments,core.visible_event_key,core.node_visibility,core.test_suite_status,
            core.verification_plan_status,core.graph_edges TO crewloom_app;
        GRANT DELETE ON core.task_approved_plans,core.shared_update_subscriptions TO crewloom_app;
        REVOKE UPDATE ON core.idempotency_records FROM crewloom_app;
        GRANT UPDATE(status,response_status,response_body,result_resource_id,completed_at,
                     full_response_expires_at,minimal_record_expires_at) ON core.idempotency_records TO crewloom_app;
        GRANT USAGE ON SEQUENCE core.shared_update_deliveries_delivery_id_seq TO crewloom_app;
        REVOKE ALL ON FUNCTION core.record_deletion_receipt(uuid,uuid,text,text,text,timestamptz),
            core.purge_pool(uuid,uuid),core.purge_next_pool() FROM crewloom_app;
    END IF;
    IF to_regrole('crewloom_deletion_coordinator') IS NOT NULL THEN
        GRANT USAGE ON SCHEMA core TO crewloom_deletion_coordinator;
        GRANT SELECT ON core.service_pool_assignments, core.knowledge_pools, core.pool_deletions, core.derived_jobs, core.verification_runs,
            core.merge_operations, core.idempotency_records TO crewloom_deletion_coordinator;
        GRANT SELECT(task_node_id,pool_id,review_id) ON core.review_packages TO crewloom_deletion_coordinator;
        GRANT UPDATE(pool_revision) ON core.knowledge_pools TO crewloom_deletion_coordinator;
        GRANT UPDATE(state,retain_until,last_error,updated_at) ON core.pool_deletions TO crewloom_deletion_coordinator;
        GRANT UPDATE(state,cancelled_at,cancelled_by,cancellation_reason) ON core.verification_runs TO crewloom_deletion_coordinator;
        GRANT UPDATE(state,error,claim_token,locked_until,completed_at) ON core.derived_jobs TO crewloom_deletion_coordinator;
        GRANT INSERT ON core.outbox_events, core.idempotency_records TO crewloom_deletion_coordinator;
        REVOKE ALL ON FUNCTION core.purge_pool(uuid,uuid),core.purge_next_pool() FROM crewloom_deletion_coordinator;
        GRANT EXECUTE ON FUNCTION core.record_deletion_receipt(uuid,uuid,text,text,text,timestamptz)
            TO crewloom_deletion_coordinator;
    END IF;
    IF to_regrole('crewloom_purger') IS NOT NULL THEN
        GRANT USAGE ON SCHEMA core TO crewloom_purger;
        REVOKE ALL ON FUNCTION core.record_deletion_receipt(uuid,uuid,text,text,text,timestamptz) FROM crewloom_purger;
        GRANT EXECUTE ON FUNCTION core.purge_pool(uuid,uuid), core.purge_next_pool() TO crewloom_purger;
    END IF;
END
$grants$;
