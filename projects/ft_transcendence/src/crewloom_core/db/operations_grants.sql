DO $operations$
DECLARE
    runtime_role text;
BEGIN
    FOREACH runtime_role IN ARRAY ARRAY['crewloom_app','crewloom_deletion_coordinator','crewloom_purger']
    LOOP
        IF to_regrole(runtime_role) IS NOT NULL THEN
            EXECUTE format('GRANT SELECT ON core.schema_migrations TO %I',runtime_role);
            EXECUTE format('REVOKE ALL ON FUNCTION core.finish_admitted_pool(uuid,uuid),core.finish_next_admitted_pool() FROM %I',runtime_role);
        END IF;
    END LOOP;
    IF to_regrole('crewloom_app') IS NOT NULL THEN
        GRANT SELECT ON core.backup_requests TO crewloom_app;
        GRANT INSERT(backup_id), UPDATE(resumed_at) ON core.backup_requests TO crewloom_app;
        GRANT SELECT,INSERT,UPDATE ON core.analysis_worker_instances TO crewloom_app;
    END IF;
    IF to_regrole('crewloom_deletion_coordinator') IS NOT NULL THEN
        GRANT SELECT ON core.backup_requests TO crewloom_deletion_coordinator;
    END IF;
END
$operations$;
