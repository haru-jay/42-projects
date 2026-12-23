CREATE TABLE node_layouts (
    pool_id UUID NOT NULL,
    node_id VARCHAR(128) NOT NULL,
    position JSONB NOT NULL,
    PRIMARY KEY (pool_id, node_id),
    FOREIGN KEY (pool_id, node_id) REFERENCES knowledge_nodes
);

-- Project relations from their current immutable source. This also handles
-- older revisions and forward references without a competing write path.
CREATE VIEW graph_edges AS
WITH current_content AS (
    SELECT n.pool_id,n.node_id,n.current_revision,n.node_type,r.content
    FROM knowledge_nodes n JOIN node_revisions r ON
      (r.pool_id,r.node_id,r.revision_number)=(n.pool_id,n.node_id,n.current_revision)
    WHERE NOT n.archived
), branches AS (
    SELECT n.*,entry->>'target_uf_node_id' AS destination,entry->>'contract_node_id' AS contract
    FROM current_content n
    CROSS JOIN LATERAL jsonb_array_elements(n.content->'flow_transitions'->'next_branches') entry
    WHERE n.node_type='USERFLOW'
)
SELECT n.pool_id,n.node_id AS source_node_id,n.current_revision AS source_revision,
       rel->>'target_node_id' AS target_node_id,rel->>'relation_type' AS relation_type,
       NULL::text AS branch_destination,NULL::text AS pack_owner
FROM current_content n CROSS JOIN LATERAL jsonb_array_elements(n.content->'relations') rel
UNION ALL
SELECT pool_id,node_id,current_revision,destination,'FLOWS_TO',NULL,NULL FROM branches
UNION ALL
SELECT pool_id,node_id,current_revision,contract,'REQUIRES_CONTRACT',destination,NULL
FROM branches WHERE contract IS NOT NULL
UNION ALL
SELECT t.pool_id,t.task_node_id,n.current_revision,i.node_id,'REQUIRES',NULL,NULL
FROM tasks t JOIN current_content n ON (n.pool_id,n.node_id)=(t.pool_id,t.task_node_id)
JOIN task_requirement_items i ON (i.pool_id,i.task_node_id,i.requirements_revision)=
    (t.pool_id,t.task_node_id,t.current_requirements_revision)
UNION ALL
SELECT t.pool_id,t.task_node_id,n.current_revision,goal,'TARGETS',NULL,NULL
FROM tasks t JOIN current_content n ON (n.pool_id,n.node_id)=(t.pool_id,t.task_node_id)
JOIN task_planning_revisions p ON (p.pool_id,p.task_node_id,p.revision)=
    (t.pool_id,t.task_node_id,t.current_planning_revision)
CROSS JOIN LATERAL jsonb_array_elements_text(p.goal_node_ids) goal
UNION ALL
SELECT p.pool_id,p.task_node_id,n.current_revision,i.node_id,'REFERENCES',NULL,p.actor_user_id
FROM session_current_packs p JOIN current_content n ON (n.pool_id,n.node_id)=(p.pool_id,p.task_node_id)
JOIN actor_snapshots a ON (a.pool_id,a.user_id)=(p.pool_id,p.actor_user_id) AND a.is_active
JOIN context_pack_items i ON (i.pool_id,i.pack_id)=(p.pool_id,p.pack_id)
WHERE NOT i.binding AND NOT EXISTS (
    SELECT FROM context_pack_items b JOIN node_visibility v USING(pool_id,node_id)
    WHERE b.pool_id=p.pool_id AND b.pack_id=p.pack_id AND b.binding AND
        (v.archived OR (core.role_rank(a.role) >= core.role_rank(v.min_role)) IS NOT TRUE)
);
