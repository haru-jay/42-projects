-- A task's approved title/description can retain information from an earlier
-- goal even after a planner changes its schedule. Keep those source identities.
CREATE TABLE task_content_sources (
    pool_id UUID NOT NULL,
    task_node_id VARCHAR(128) NOT NULL,
    source_node_id VARCHAR(128) NOT NULL,
    PRIMARY KEY (pool_id,task_node_id,source_node_id),
    FOREIGN KEY (pool_id,task_node_id) REFERENCES tasks,
    FOREIGN KEY (pool_id,source_node_id) REFERENCES knowledge_nodes
);

CREATE FUNCTION core.role_rank(value text) RETURNS int
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
    SELECT array_position(ARRAY['GUEST','DEVELOPER','REVIEWER','ADMIN','OWNER'], value)
$$;
CREATE FUNCTION core.role_at_rank(value int) RETURNS text
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
    SELECT (ARRAY['GUEST','DEVELOPER','REVIEWER','ADMIN','OWNER'])[value]
$$;

CREATE FUNCTION core.task_source_guard(pid uuid, task_id varchar)
RETURNS TABLE(minimum int, blocked boolean) LANGUAGE sql STABLE AS $$
    WITH RECURSIVE ancestors(node_id) AS (
        SELECT source_node_id FROM core.task_content_sources
        WHERE pool_id=pid AND task_node_id=task_id
        UNION
        SELECT s.source_node_id FROM ancestors a JOIN core.task_content_sources s
            ON s.pool_id=pid AND s.task_node_id=a.node_id
    )
    SELECT max(core.role_rank(n.min_role)), bool_or(n.archived)
    FROM ancestors a JOIN core.knowledge_nodes n ON n.pool_id=pid AND n.node_id=a.node_id
    WHERE a.node_id<>task_id
$$;

-- NULL effective min_role grants access to no role, including archived-history
-- queries. The physical node retains its canonical declared role and lifecycle.
CREATE VIEW node_visibility AS
    SELECT n.pool_id,n.node_id,n.node_type,n.current_revision,
           CASE WHEN g.blocked THEN NULL ELSE
             core.role_at_rank(greatest(core.role_rank(n.min_role),g.minimum)) END AS min_role,
           n.archived OR coalesce(g.blocked,false) AS archived
    FROM core.knowledge_nodes n
    LEFT JOIN LATERAL core.task_source_guard(n.pool_id,n.node_id) g ON n.node_type='TASK';

CREATE FUNCTION core.remember_task_sources(pid uuid, tid varchar, goals jsonb) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO core.task_content_sources
        SELECT pid,tid,id FROM jsonb_array_elements_text(goals) source(id)
        WHERE id<>tid ON CONFLICT DO NOTHING;
    UPDATE core.knowledge_nodes n SET min_role=core.role_at_rank(g.minimum)
        FROM core.task_source_guard(pid,tid) g
        WHERE n.pool_id=pid AND n.node_id=tid AND core.role_rank(n.min_role)<g.minimum;
END;
$$;

CREATE FUNCTION core.capture_task_goals() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE milestone_goals jsonb;
BEGIN
    SELECT goal_node_ids INTO milestone_goals FROM core.milestones
        WHERE pool_id=NEW.pool_id AND milestone_id=NEW.milestone_id;
    PERFORM core.remember_task_sources(NEW.pool_id,NEW.task_node_id,
        NEW.goal_node_ids || coalesce(milestone_goals,'[]'));
    RETURN NEW;
END;
$$;
CREATE TRIGGER capture_task_sources AFTER INSERT ON task_planning_revisions
    FOR EACH ROW EXECUTE FUNCTION core.capture_task_goals();

CREATE FUNCTION core.capture_milestone_goals() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM core.remember_task_sources(NEW.pool_id,p.task_node_id,NEW.goal_node_ids)
        FROM core.task_planning_revisions p JOIN core.tasks t ON
          (p.pool_id,p.task_node_id,p.revision)=(t.pool_id,t.task_node_id,t.current_planning_revision)
        WHERE p.pool_id=NEW.pool_id AND p.milestone_id=NEW.milestone_id;
    RETURN NEW;
END;
$$;
CREATE TRIGGER capture_milestone_sources AFTER UPDATE OF goal_node_ids ON milestones
    FOR EACH ROW EXECUTE FUNCTION core.capture_milestone_goals();

INSERT INTO task_content_sources
    SELECT DISTINCT p.pool_id,p.task_node_id,goal.id
    FROM task_planning_revisions p LEFT JOIN milestones m USING (pool_id,milestone_id)
    CROSS JOIN LATERAL jsonb_array_elements_text(p.goal_node_ids || coalesce(m.goal_node_ids,'[]')) goal(id)
    WHERE p.task_node_id<>goal.id;
UPDATE knowledge_nodes n SET min_role=v.min_role FROM node_visibility v
    WHERE (n.pool_id,n.node_id)=(v.pool_id,v.node_id) AND core.role_rank(n.min_role)<core.role_rank(v.min_role);

ALTER TABLE task_creation_proposals ADD COLUMN min_role text NOT NULL DEFAULT 'GUEST';
ALTER TABLE planning_changes ADD COLUMN min_role text NOT NULL DEFAULT 'GUEST';

CREATE FUNCTION core.planning_source_rank(pid uuid, plan jsonb) RETURNS int
LANGUAGE sql STABLE AS $$
    SELECT coalesce(max(core.role_rank(n.min_role)),1)
    FROM jsonb_array_elements_text(coalesce(plan->'goal_node_ids','[]') || coalesce((
        SELECT goal_node_ids FROM core.milestones WHERE pool_id=pid AND milestone_id=(plan->>'milestone_id')::uuid
    ),'[]')) goal(id)
    JOIN core.node_visibility n ON n.pool_id=pid AND n.node_id=goal.id
$$;
UPDATE task_creation_proposals SET min_role=core.role_at_rank(core.planning_source_rank(pool_id,proposed->'task'));
UPDATE planning_changes SET min_role=core.role_at_rank(core.planning_source_rank(pool_id,proposed));

CREATE FUNCTION core.capture_proposal_floor() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_TABLE_NAME='task_creation_proposals' THEN
        NEW.min_role := core.role_at_rank(core.planning_source_rank(NEW.pool_id,NEW.proposed->'task'));
    ELSE
        SELECT core.role_at_rank(greatest(core.role_rank(n.min_role),core.planning_source_rank(NEW.pool_id,NEW.proposed)))
        INTO NEW.min_role FROM core.node_visibility n WHERE n.pool_id=NEW.pool_id AND n.node_id=NEW.task_node_id;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER capture_task_proposal_floor BEFORE INSERT ON task_creation_proposals
    FOR EACH ROW EXECUTE FUNCTION core.capture_proposal_floor();
CREATE TRIGGER capture_planning_proposal_floor BEFORE INSERT ON planning_changes
    FOR EACH ROW EXECUTE FUNCTION core.capture_proposal_floor();
