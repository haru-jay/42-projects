-- The deployment owner manages defaults and current project assignments.
CREATE TABLE core.service_org_defaults (
    org_id text NOT NULL,
    principal text NOT NULL CHECK (principal <> ''),
    PRIMARY KEY (org_id, principal)
);

CREATE TABLE core.service_pool_assignments (
    pool_id uuid NOT NULL REFERENCES core.knowledge_pools(pool_id),
    principal text NOT NULL CHECK (principal <> ''),
    PRIMARY KEY (pool_id, principal)
);

CREATE FUNCTION core.assign_new_pool_services() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    INSERT INTO core.service_pool_assignments (pool_id, principal)
        SELECT NEW.pool_id, principal FROM core.service_org_defaults WHERE org_id = NEW.org_id;
    RETURN NEW;
END
$$;
REVOKE ALL ON FUNCTION core.assign_new_pool_services() FROM PUBLIC;
CREATE TRIGGER assign_new_pool_services AFTER INSERT ON core.knowledge_pools
FOR EACH ROW EXECUTE FUNCTION core.assign_new_pool_services();
