CREATE TABLE tasks (
    pool_id UUID NOT NULL,
    task_node_id VARCHAR(128) NOT NULL,
    lifecycle TEXT NOT NULL DEFAULT 'OPEN'
        CHECK (lifecycle IN ('OPEN','IN_PROGRESS','DONE','ARCHIVED')),
    work_kind TEXT NOT NULL CHECK (work_kind IN ('CODE','DOCUMENTATION')),
    current_requirements_revision INT NOT NULL DEFAULT 1,
    current_planning_revision INT NOT NULL DEFAULT 1,
    active_change_scope_hash CHAR(64),
    active_run_id UUID,
    PRIMARY KEY (pool_id, task_node_id),
    FOREIGN KEY (pool_id, task_node_id) REFERENCES knowledge_nodes(pool_id, node_id)
);
CREATE TABLE task_requirement_revisions (
    pool_id UUID NOT NULL,
    task_node_id VARCHAR(128) NOT NULL,
    requirements_revision INT NOT NULL CHECK (requirements_revision > 0),
    approved_by VARCHAR(128),
    state TEXT NOT NULL CHECK (state IN ('DRAFT','APPROVED')),
    reason TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_xid XID8 NOT NULL DEFAULT pg_current_xact_id(),
    PRIMARY KEY (pool_id, task_node_id, requirements_revision),
    FOREIGN KEY (pool_id, task_node_id) REFERENCES tasks
);
ALTER TABLE tasks ADD CONSTRAINT current_requirements_exist
    FOREIGN KEY (pool_id, task_node_id, current_requirements_revision)
    REFERENCES task_requirement_revisions
    DEFERRABLE INITIALLY DEFERRED;
CREATE TABLE task_requirement_items (
    pool_id UUID NOT NULL,
    task_node_id VARCHAR(128) NOT NULL,
    requirements_revision INT NOT NULL,
    node_id VARCHAR(128) NOT NULL,
    PRIMARY KEY (pool_id, task_node_id, requirements_revision, node_id),
    FOREIGN KEY (pool_id, task_node_id, requirements_revision) REFERENCES task_requirement_revisions,
    FOREIGN KEY (pool_id, node_id) REFERENCES knowledge_nodes
);

CREATE TABLE milestones (
    milestone_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pool_id UUID NOT NULL REFERENCES knowledge_pools,
    revision BIGINT NOT NULL DEFAULT 1,
    title TEXT NOT NULL,
    target_date DATE,
    goal_node_ids JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (pool_id, milestone_id)
);
CREATE TABLE task_planning_revisions (
    pool_id UUID NOT NULL,
    task_node_id VARCHAR(128) NOT NULL,
    revision INT NOT NULL,
    description TEXT NOT NULL,
    assignee_user_ids JSONB NOT NULL,
    due_date DATE,
    milestone_id UUID,
    goal_node_ids JSONB NOT NULL,
    changed_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (pool_id, task_node_id, revision),
    FOREIGN KEY (pool_id, task_node_id) REFERENCES tasks,
    FOREIGN KEY (pool_id, milestone_id) REFERENCES milestones(pool_id, milestone_id)
);
ALTER TABLE tasks ADD CONSTRAINT current_planning_exists
    FOREIGN KEY (pool_id, task_node_id, current_planning_revision)
    REFERENCES task_planning_revisions DEFERRABLE INITIALLY DEFERRED;
CREATE TABLE planning_changes (
    change_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pool_id UUID NOT NULL,
    task_node_id VARCHAR(128) NOT NULL,
    expected_planning_revision INT NOT NULL,
    proposed JSONB NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('PENDING','APPLIED','REJECTED','CONFLICT','NOTIFIED')),
    policy_revision BIGINT NOT NULL,
    proposed_by TEXT NOT NULL,
    resolved_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (pool_id, task_node_id) REFERENCES tasks,
    FOREIGN KEY (pool_id, policy_revision) REFERENCES pool_policy_revisions(pool_id, revision)
);
CREATE TABLE task_creation_proposals (
    proposal_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pool_id UUID NOT NULL REFERENCES knowledge_pools,
    proposed JSONB NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('PENDING','APPLIED','REJECTED','CONFLICT','NOTIFIED')),
    effective_policy_revision BIGINT NOT NULL,
    proposed_by TEXT NOT NULL,
    resolved_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (pool_id, effective_policy_revision) REFERENCES pool_policy_revisions(pool_id, revision)
);

CREATE INDEX planning_changes_by_pool ON planning_changes(pool_id, created_at, change_id);
CREATE INDEX task_creation_by_pool ON task_creation_proposals(pool_id, created_at, proposal_id);
CREATE INDEX milestones_by_pool ON milestones(pool_id, created_at, milestone_id);
CREATE INDEX task_planning_by_milestone ON task_planning_revisions(pool_id, milestone_id);

CREATE FUNCTION stamp_creation_transaction() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.created_xid := pg_current_xact_id();
    RETURN NEW;
END;
$$;
CREATE TRIGGER requirements_creation_xid BEFORE INSERT ON task_requirement_revisions
    FOR EACH ROW EXECUTE FUNCTION stamp_creation_transaction();

CREATE FUNCTION require_requirement_creation_transaction() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM core.task_requirement_revisions r
        WHERE (r.pool_id, r.task_node_id, r.requirements_revision) =
              (NEW.pool_id, NEW.task_node_id, NEW.requirements_revision)
          AND r.created_xid = pg_current_xact_id()
    ) THEN
        RAISE EXCEPTION 'cannot append to a sealed aggregate: %', TG_TABLE_NAME;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER requirement_item_creation_tx BEFORE INSERT ON task_requirement_items
    FOR EACH ROW EXECUTE FUNCTION require_requirement_creation_transaction();
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON task_requirement_revisions
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON task_requirement_items
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();
CREATE TRIGGER immutable_fact BEFORE UPDATE OR DELETE ON task_planning_revisions
    FOR EACH ROW EXECUTE FUNCTION reject_fact_mutation();

-- Initialize TASK nodes written when only the knowledge schema was installed.
INSERT INTO tasks (pool_id, task_node_id, lifecycle, work_kind)
    SELECT pool_id, node_id, CASE WHEN archived THEN 'ARCHIVED' ELSE 'OPEN' END, 'CODE'
    FROM knowledge_nodes WHERE node_type = 'TASK';
INSERT INTO task_planning_revisions
    (pool_id, task_node_id, revision, description, assignee_user_ids, goal_node_ids, changed_by)
    SELECT t.pool_id, t.task_node_id, 1, r.content->>'content_markdown', '[]', '[]', r.created_by
    FROM tasks t JOIN node_revisions r
      ON (r.pool_id, r.node_id, r.revision_number) = (t.pool_id, t.task_node_id, 1);
INSERT INTO task_requirement_revisions (pool_id, task_node_id, requirements_revision, state, reason)
    SELECT pool_id, task_node_id, 1, 'DRAFT', 'Task created' FROM tasks;
