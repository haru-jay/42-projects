CREATE TABLE backup_requests (
    backup_id uuid PRIMARY KEY,
    requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    resumed_at timestamptz
);
CREATE UNIQUE INDEX one_active_backup ON backup_requests ((true)) WHERE resumed_at IS NULL;

-- Keep the expected worker identities across restarts. A dead instance cannot acknowledge a backup.
CREATE TABLE analysis_worker_instances (
    instance_id text PRIMARY KEY,
    backend_pid integer NOT NULL,
    backend_start timestamptz NOT NULL,
    last_poll timestamptz NOT NULL,
    acknowledged_backup uuid REFERENCES backup_requests
);

-- Fence the maintenance login's SQL entry points, including clients invoking them directly.
ALTER FUNCTION purge_pool(uuid,uuid) RENAME TO finish_admitted_pool;
ALTER FUNCTION purge_next_pool() RENAME TO finish_next_admitted_pool;
CREATE FUNCTION admit_purger() RETURNS boolean LANGUAGE plpgsql VOLATILE
    SET search_path = pg_catalog, core, pg_temp AS $$
BEGIN
    IF current_setting('transaction_isolation') NOT IN ('read committed','read uncommitted')
       OR EXISTS (SELECT FROM core.backup_requests WHERE resumed_at IS NULL) THEN
        RETURN false;
    END IF;
    -- Same transaction lock used by API intake and counted by the backup status operation.
    PERFORM pg_advisory_xact_lock_shared(277511, 1);
    RETURN NOT EXISTS (SELECT FROM core.backup_requests WHERE resumed_at IS NULL);
END
$$;
CREATE FUNCTION purge_pool(p_pool uuid, p_deletion uuid) RETURNS text
    LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, core, pg_temp AS $$
    SELECT CASE WHEN core.admit_purger() THEN core.finish_admitted_pool(p_pool,p_deletion) ELSE 'NOT_READY' END
$$;
CREATE FUNCTION purge_next_pool() RETURNS text
    LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, core, pg_temp AS $$
    SELECT CASE WHEN core.admit_purger() THEN core.finish_next_admitted_pool() ELSE 'NOT_READY' END
$$;
REVOKE ALL ON FUNCTION admit_purger(), purge_pool(uuid,uuid), purge_next_pool() FROM PUBLIC;
