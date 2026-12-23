"""Pool-local knowledge and immutable, versioned publication of reviewed content."""
from __future__ import annotations

import re
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from crewloom_core.api.access import DomainError, missing, role_allows
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import reservations



def conflict(message="The current revision has changed"):
    return DomainError(409, s.ErrorCode.REVISION_CONFLICT, message)


def _roles(ctx):
    return [role.value for role in s.RoleEnum if role_allows(ctx.role, role.value)]


def _maximum_role(roles):
    highest = "GUEST"
    for role in roles:
        if role_allows(role, highest):
            highest = role
    return highest


def _dicts(ctx, statement, params):
    with ctx.db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(statement, params).fetchall()


def _json(value):
    return Jsonb(value.model_dump(mode="json"))


def _event(ctx, node_id, *, revision=None, proposal_id=None, previous_role=None, new_role=None):
    kind = "PROPOSAL_CHANGED" if proposal_id else "NODE_CHANGED"
    event = s.NodeEventData(event_type=kind, node_id=node_id, revision=revision, proposal_id=proposal_id)
    ctx.db.execute("""
        INSERT INTO core.outbox_events (pool_id,pool_revision,event_type,payload,previous_min_role,new_min_role)
        VALUES (%s,%s,%s,%s,%s,%s)
    """, (ctx.pool_id, ctx.pool_revision + 1, kind, _json(event), previous_role, new_role))


def _metadata(ctx, node_id, *, include_archived=False, lock=False):
    query = """
        SELECT current_revision, min_role, node_type, archived
        FROM core.node_visibility WHERE pool_id = %s AND node_id = %s
    """
    if lock:
        ctx.db.execute("SELECT 1 FROM core.knowledge_nodes WHERE pool_id=%s AND node_id=%s FOR UPDATE",
                       (ctx.pool_id, node_id))
    row = ctx.db.execute(query, (ctx.pool_id, node_id)).fetchone()
    if row and (row[1] is None or not role_allows(ctx.role, row[1]) or (row[3] and not include_archived)):
        raise missing()
    return row


def _reference_ids(content):
    branches = content.flow_transitions.next_branches if content.flow_transitions else []
    ids = {relation.target_node_id for relation in content.relations}
    ids.update(branch.target_uf_node_id for branch in branches)
    ids.update(branch.contract_node_id for branch in branches if branch.contract_node_id)
    return ids


def _map_references(content, targets):
    relations = [r.model_copy(update={"target_node_id": targets[r.target_node_id]})
                 for r in content.relations if r.target_node_id in targets]
    result = content.model_copy(update={"relations": relations})
    if content.flow_transitions:
        result.flow_transitions = s.FlowTransitions(next_branches=[
            b.model_copy(update={"target_uf_node_id": targets[b.target_uf_node_id],
                                 "contract_node_id": targets.get(b.contract_node_id)})
            for b in content.flow_transitions.next_branches if b.target_uf_node_id in targets
        ])
    return result


def visible_content(ctx, content: s.KnowledgeContent) -> s.KnowledgeContent:
    """Project outgoing references against current visibility, including historical reads."""
    ids = _reference_ids(content)
    if not ids:
        return content
    rows = ctx.db.execute("""
        SELECT node_id FROM core.node_visibility
        WHERE pool_id = %s AND node_id = ANY(%s) AND NOT archived AND min_role = ANY(%s)
    """, (ctx.pool_id, list(ids), _roles(ctx)))
    return _map_references(content, {node_id: node_id for node_id, in rows})


_NODE_SELECT = """
    SELECT k.node_id, k.node_type, k.min_role, k.archived, r.revision_number AS revision,
           r.content, r.author_snapshot, r.change_reason, r.created_at,
           l.source_pool_id, l.source_node_id, l.source_revision, l.source_title,
           l.source_content_hash, src.min_role AS source_min_role, a.role AS source_actor_role
    FROM core.node_visibility k JOIN core.node_revisions r USING (pool_id, node_id)
    LEFT JOIN core.org_shared_links l ON (l.destination_pool_id,l.destination_node_id,l.destination_revision)
        = (r.pool_id,r.node_id,r.revision_number)
    LEFT JOIN core.knowledge_pools p ON p.pool_id = l.source_pool_id AND p.lifecycle = 'ACTIVE'
    LEFT JOIN core.node_visibility src ON src.pool_id = p.pool_id AND src.node_id = l.source_node_id
        AND NOT src.archived
    LEFT JOIN core.actor_snapshots a ON a.pool_id = p.pool_id AND a.user_id = %s AND a.is_active
    WHERE k.pool_id = %s AND k.min_role = ANY(%s)
"""


def _provenance(row):
    if row["source_pool_id"] is None:
        return None
    return s.SharedSourceProvenance(
        **{k: row[k] for k in ("source_pool_id", "source_node_id", "source_revision",
                               "source_title", "source_content_hash")},
        source_available=bool(row["source_actor_role"] and row["source_min_role"]
                              and role_allows(row["source_actor_role"], row["source_min_role"])),
    )


def _node_view(ctx, row):
    return s.KnowledgeNodeView(
        **{k: row[k] for k in ("node_id", "node_type", "revision", "min_role", "archived")},
        content=visible_content(ctx, s.KnowledgeContent.model_validate(row["content"])),
        shared_source=_provenance(row),
    )


def read_node(ctx, node_id, revision=None, *, include_archived=False):
    rows = _dicts(ctx, _NODE_SELECT + """
        AND k.node_id = %s AND (NOT k.archived OR %s)
        AND r.revision_number = COALESCE(%s, k.current_revision)
    """, (ctx.actor, ctx.pool_id, _roles(ctx), node_id, include_archived, revision))
    if not rows:
        raise missing()
    return _node_view(ctx, rows[0])


def _append_revision(ctx, node_id, revision, content, reason, author, approved_by=None):
    result = ctx.db.execute("""
        INSERT INTO core.node_revisions (pool_id, node_id, revision_number, content, change_reason,
                                        created_by, approved_by, author_snapshot)
        SELECT %s, %s, %s, %s, %s, %s, %s,
               jsonb_build_object('user_id', user_id, 'display_name', display_name,
                                  'role', role, 'domain_label', domain_label, 'is_active', is_active)
        FROM core.actor_snapshots WHERE pool_id = %s AND user_id = %s
    """, (ctx.pool_id, node_id, revision, _json(content), reason, author, approved_by or ctx.actor,
          ctx.pool_id, author))
    if result.rowcount != 1:
        raise missing()
    from crewloom_core.db.rag import on_approved_revision
    on_approved_revision(ctx, node_id, revision)


def create_node(ctx, payload: s.NodeCreateRequest, *, task=None, created_by=None, approved_by=None):
    if not role_allows(ctx.role, payload.min_role):
        raise DomainError(403, s.ErrorCode.FORBIDDEN, "The requested access level exceeds your role")
    row = ctx.db.execute("""
        INSERT INTO core.knowledge_nodes (pool_id,node_id,node_type,current_revision,min_role)
        VALUES (%s,%s,%s,1,%s) ON CONFLICT DO NOTHING RETURNING node_id
    """, (ctx.pool_id, payload.node_id, payload.node_type.value, payload.min_role.value)).fetchone()
    if row is None:
        _metadata(ctx, payload.node_id)
        raise conflict("The node already exists")
    _append_revision(ctx, payload.node_id, 1, payload.content, payload.change_reason, created_by or ctx.actor, approved_by)
    if payload.node_type == s.NodeTypeEnum.TASK:
        from crewloom_core.db.tasks import initialize_task
        initialize_task(ctx, payload, task, changed_by=approved_by)
    _event(ctx, payload.node_id, revision=1)
    return read_node(ctx, payload.node_id)


def archive_node(ctx, node_id, payload):
    meta = _metadata(ctx, node_id, lock=True)
    if meta is None:
        raise missing()
    if meta[0] != payload.expected_current_revision:
        raise conflict()
    if reservations.node_reserved(ctx, node_id) or (meta[2] == "TASK" and reservations.task_reserved(ctx, node_id)):
        raise reservations.busy()
    if meta[2] == "TASK":
        from crewloom_core.db.tasks import archive_task
        archive_task(ctx, node_id)
    ctx.db.execute("""
        UPDATE core.knowledge_nodes SET archived = TRUE, archive_reason = %s, archived_by = %s
        WHERE pool_id = %s AND node_id = %s
    """, (payload.reason, ctx.actor, ctx.pool_id, node_id))
    _event(ctx, node_id, revision=meta[0], previous_role=meta[1])
    return read_node(ctx, node_id, include_archived=True)


def update_access(ctx, node_id, payload):
    meta = _metadata(ctx, node_id, include_archived=True, lock=True)
    if meta is None:
        raise missing()
    if meta[1] != payload.expected_min_role:
        raise conflict("The node access level has changed")
    if not role_allows(ctx.role, payload.min_role):
        raise DomainError(403, s.ErrorCode.FORBIDDEN, "The requested access level exceeds your role")
    ctx.db.execute("UPDATE core.knowledge_nodes SET min_role = %s WHERE pool_id = %s AND node_id = %s",
                   (payload.min_role.value, ctx.pool_id, node_id))
    updated = read_node(ctx, node_id, include_archived=True)
    if updated.min_role != payload.min_role:
        raise DomainError(409, s.ErrorCode.REAPPROVAL_REQUIRED, "The task retains more restricted source content")
    if not role_allows(meta[1], updated.min_role):
        reservations.invalidate_operations(ctx)
    _event(ctx, node_id, revision=meta[0], previous_role=meta[1], new_role=payload.min_role.value)
    return read_node(ctx, node_id, include_archived=True)


# Query tokens may carry Korean case/topic particles that are absent in the document.
_PARTICLE = r"(?:으로부터|에게서|에서는|으로는|부터|까지|에서|에게|으로|처럼|보다|이나|은|는|이|가|을|를|와|과|의|에|도|로|만)"
_PARTICLES = re.compile(r"(?<=[가-힣A-Za-z0-9])" + _PARTICLE + "$")


def list_nodes(ctx, query):
    terms = (query.query or "").lower().split()
    clauses = ["r.revision_number = k.current_revision"]
    params = [ctx.actor, ctx.pool_id, _roles(ctx)]
    if not query.include_archived:
        clauses.append("NOT k.archived")
    if query.node_types:
        clauses.append("k.node_type = ANY(%s)")
        params.append([kind.value for kind in query.node_types])
    document = "lower((r.content->>'title') || ' ' || (r.content->>'content_markdown'))"
    for term in terms:
        match = f"strpos({document}, %s) > 0"
        params.append(term)
        stem = _PARTICLES.sub("", term)
        if stem != term:
            # Stripping the last syllable alone would make 사과 match 사람.
            match += f" OR {document} ~ %s"
            params.append(re.escape(stem) + _PARTICLE + r"?(?![가-힣A-Za-z0-9])")
        clauses.append("(" + match + ")")
    order = "r.created_at DESC, k.node_id"
    if query.sort_by == "TITLE_ASC":
        order = "r.content->>'title', " + order
    rows = _dicts(ctx, _NODE_SELECT + " AND " + " AND ".join(clauses) + " ORDER BY " + order, params)
    page = ctx.page(rows, query, key=lambda r: r["node_id"])
    items = [_node_view(ctx, row) for row in page["items"]]
    return s.NodeListResponse(**(page | {"items": items}), total_count=len(rows))


def list_revisions(ctx, node_id, query):
    if _metadata(ctx, node_id) is None:
        raise missing()
    rows = _dicts(ctx, _NODE_SELECT + " AND k.node_id = %s AND NOT k.archived ORDER BY r.revision_number DESC",
                  (ctx.actor, ctx.pool_id, _roles(ctx), node_id))
    page = ctx.page(rows, query, key=lambda row: row["revision"])
    items = [s.NodeRevisionView(
        node_id=node_id, revision=row["revision"], changed_by=row["author_snapshot"],
        changed_at=row["created_at"], change_reason=row["change_reason"], shared_source=_provenance(row),
        content=visible_content(ctx, s.KnowledgeContent.model_validate(row["content"])),
    ) for row in page["items"]]
    return s.RevisionListResponse(**(page | {"items": items}))


_PROPOSAL_SELECT = """
    SELECT p.proposal_id, p.operation, p.target_node_id, COALESCE(p.base_revision,0) AS base_revision,
           p.node_type, p.proposed_content, p.min_role, p.source_node_ids, p.change_reason,
           p.proposer_principal AS proposer_id, p.effective_policy_revision, p.effective_policy_mode, p.status,
           p.resulting_revision, p.resolved_by, p.created_at, p.resolved_at,
           ARRAY(SELECT k.min_role FROM core.node_visibility k WHERE k.pool_id = p.pool_id
                 AND (k.node_id = p.target_node_id OR p.source_node_ids ? k.node_id)) AS dependency_roles,
           EXISTS(SELECT 1 FROM core.node_visibility k WHERE k.pool_id = p.pool_id AND k.archived
                  AND (k.node_id = p.target_node_id OR p.source_node_ids ? k.node_id)) AS has_archived,
           l.source_pool_id, src.min_role AS source_min_role, a.role AS source_actor_role
    FROM core.change_proposals p
    LEFT JOIN core.proposal_shared_sources l USING (proposal_id)
    LEFT JOIN core.knowledge_pools sp ON sp.pool_id = l.source_pool_id AND sp.lifecycle = 'ACTIVE'
    LEFT JOIN core.node_visibility src ON src.pool_id = sp.pool_id AND src.node_id = l.source_node_id
        AND NOT src.archived
    LEFT JOIN core.actor_snapshots a ON a.pool_id = sp.pool_id AND a.user_id = %s AND a.is_active
    WHERE p.pool_id = %s AND p.min_role = ANY(%s)
"""


def _effective_proposal_role(ctx, row):
    if row["has_archived"]:
        return None
    roles = [row["min_role"], *row["dependency_roles"]]
    if row["source_pool_id"]:
        if not row["source_actor_role"] or not row["source_min_role"]:
            return None
        if not role_allows(row["source_actor_role"], row["source_min_role"]):
            return None
        roles.append(row["source_min_role"])
    effective = _maximum_role(roles)
    return effective if role_allows(ctx.role, effective) else None


def _proposal_view(ctx, row):
    role = _effective_proposal_role(ctx, row)
    if role is None:
        raise missing()
    data = {field: row[field] for field in s.ProposalResponse.model_fields}
    data["min_role"] = role
    data["proposed_content"] = visible_content(ctx, s.KnowledgeContent.model_validate(row["proposed_content"]))
    return s.ProposalResponse(**data)


def _proposal_row(ctx, proposal_id, *, lock=False):
    query = _PROPOSAL_SELECT + " AND p.proposal_id = %s"
    if lock:
        query += " FOR UPDATE OF p"
    rows = _dicts(ctx, query, (ctx.actor, ctx.pool_id, _roles(ctx), proposal_id))
    if not rows or _effective_proposal_role(ctx, rows[0]) is None:
        raise missing()
    return rows[0]


def read_proposal(ctx, proposal_id):
    return _proposal_view(ctx, _proposal_row(ctx, proposal_id))


def list_proposals(ctx, query):
    statement = _PROPOSAL_SELECT
    params = [ctx.actor, ctx.pool_id, _roles(ctx)]
    if query.status:
        statement += " AND p.status = %s"
        params.append(query.status)
    if query.task_node_id:
        statement += " AND p.target_node_id = %s"
        params.append(query.task_node_id)
    rows = _dicts(ctx, statement + " ORDER BY p.created_at DESC, p.proposal_id", params)
    visible = [row for row in rows if _effective_proposal_role(ctx, row) is not None]
    page = ctx.page(visible, query, key=lambda r: r["proposal_id"])
    return s.ProposalListResponse(**(page | {"items": [_proposal_view(ctx, r) for r in page["items"]]}))


def _keeps_criteria(ctx, proposal):
    if not proposal.base_revision:
        return True
    current = read_node(ctx, proposal.target_node_id, proposal.base_revision)
    proposed = proposal.proposed_content.acceptance_criteria
    by_id = {item.criterion_id: item.description for item in proposed}
    return len(by_id) == len(proposed) and all(
        by_id.get(item.criterion_id) == item.description for item in current.content.acceptance_criteria
    )


def propose(ctx, payload, *, shared_source=None, follow_source=False, allow_auto=True, operator_job_id=None):
    meta = _metadata(ctx, payload.target_node_id, lock=True)
    observed = meta[0] if meta else 0
    if observed != payload.base_revision:
        raise conflict()
    node_type = meta[2] if meta else payload.node_type.value
    if payload.node_type and payload.node_type.value != node_type:
        raise DomainError(422, s.ErrorCode.VALIDATION_ERROR, "An update cannot change the node type")
    roles = [payload.min_role.value]
    if meta:
        roles.append(meta[1])
    sources = sorted(set(payload.source_node_ids))
    if sources:
        source_rows = ctx.db.execute("""
            SELECT min_role FROM core.node_visibility WHERE pool_id = %s AND node_id = ANY(%s)
            AND NOT archived AND min_role = ANY(%s) ORDER BY node_id
        """, (ctx.pool_id, sources, _roles(ctx))).fetchall()
        if len(source_rows) != len(sources):
            raise missing()
        roles.extend(row[0] for row in source_rows)
    minimum = _maximum_role(roles)
    if not role_allows(ctx.role, minimum):
        raise DomainError(403, s.ErrorCode.FORBIDDEN, "The requested access level exceeds your role")
    policy_revision, policy = ctx.db.execute("""
        SELECT revision, policy FROM core.pool_policy_revisions WHERE pool_id = %s ORDER BY revision DESC LIMIT 1
    """, (ctx.pool_id,)).fetchone()
    category = "module_contract_change" if node_type == "CONTRACT" else "ai_spec_proposal"
    mode = policy[category]
    status = "NOTIFIED" if mode == "NOTIFY_ONLY" else "PENDING"
    if status == "PENDING" and meta and reservations.node_reserved(ctx, payload.target_node_id):
        status = "WAITING_INTEGRATION"
    operator_key = None
    if operator_job_id is not None:
        operator_key = s.canonical_hash({"operation": payload.operation, "target_node_id": payload.target_node_id,
                                         "base_revision": payload.base_revision})
    proposal_id, = ctx.db.execute("""
        INSERT INTO core.change_proposals (pool_id, operation, target_node_id, node_type, base_revision,
            proposed_content, min_role, source_node_ids, change_reason, proposer_principal,
            effective_policy_revision, effective_policy_mode, status, operator_job_id, operator_proposal_key)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING proposal_id
    """, (ctx.pool_id, payload.operation, payload.target_node_id, node_type, payload.base_revision or None,
          _json(payload.proposed_content), minimum, Jsonb(sources), payload.change_reason, ctx.actor,
          policy_revision, mode, status, operator_job_id, operator_key)).fetchone()
    if shared_source:
        ctx.db.execute("""
            INSERT INTO core.proposal_shared_sources
                (proposal_id, source_pool_id, source_node_id, source_revision, source_title, source_content_hash)
            VALUES (%s,%s,%s,%s,%s,%s)
        """, (proposal_id, *shared_source))
        if follow_source:
            from crewloom_core.db.shared_updates import capture_grant
            capture_grant(ctx, proposal_id, shared_source[0])
    if (status == "PENDING" and mode == "AUTO" and allow_auto
            and (not meta or role_allows(meta[1], minimum)) and _keeps_criteria(ctx, payload)):
        return decide(ctx, proposal_id, s.ProposalDecisionRequest(
            decision="APPROVE", expected_current_revision=observed
        ), approved_by="policy-applier")
    _event(ctx, payload.target_node_id, proposal_id=proposal_id)
    return read_proposal(ctx, proposal_id)


def proposal_source_pool(ctx, proposal_id):
    return _proposal_row(ctx, proposal_id)["source_pool_id"]


def decide(ctx, proposal_id, payload, *, approved_by=None):
    row = _proposal_row(ctx, proposal_id, lock=True)
    proposal = _proposal_view(ctx, row)
    if proposal.status not in ("PENDING", "WAITING_INTEGRATION"):
        raise conflict("The proposal is no longer pending")
    meta = _metadata(ctx, proposal.target_node_id, lock=True)
    observed = meta[0] if meta else 0
    if observed != payload.expected_current_revision:
        raise conflict()
    resulting = None
    status = "REJECTED"
    if payload.decision == "APPROVE":
        if observed != proposal.base_revision:
            raise conflict("The proposal was based on a different revision")
        if reservations.node_reserved(ctx, proposal.target_node_id):
            ctx.db.execute("UPDATE core.change_proposals SET status='WAITING_INTEGRATION' WHERE proposal_id=%s",
                           (proposal_id,))
            return read_proposal(ctx, proposal_id)
        if meta and not role_allows(meta[1], proposal.min_role):
            raise DomainError(409, s.ErrorCode.REAPPROVAL_REQUIRED, "Raise the target access level before approval")
        # Persist the original content. Display projections may omit currently inaccessible targets.
        content = s.KnowledgeContent.model_validate(row["proposed_content"])
        if row["source_pool_id"]:
            _verify_shared_dependencies(ctx, proposal_id, proposal.target_node_id, content)
        resulting = observed + 1
        if meta:
            _append_revision(ctx, proposal.target_node_id, resulting, content, proposal.change_reason,
                             proposal.proposer_id, approved_by)
            ctx.db.execute("""
                UPDATE core.knowledge_nodes SET current_revision = %s WHERE pool_id = %s AND node_id = %s
            """, (resulting, ctx.pool_id, proposal.target_node_id))
            _event(ctx, proposal.target_node_id, revision=resulting)
        else:
            create_node(ctx, s.NodeCreateRequest(node_id=proposal.target_node_id, node_type=proposal.node_type,
                        min_role=proposal.min_role, content=content, change_reason=proposal.change_reason),
                        created_by=proposal.proposer_id, approved_by=approved_by)
        ctx.db.execute("""
            INSERT INTO core.org_shared_links (destination_pool_id, destination_node_id, destination_revision,
                source_pool_id, source_node_id, source_revision, source_title, source_content_hash)
            SELECT %s,%s,%s,source_pool_id,source_node_id,source_revision,source_title,source_content_hash
            FROM core.proposal_shared_sources WHERE proposal_id = %s
        """, (ctx.pool_id, proposal.target_node_id, resulting, proposal_id))
        if row["source_pool_id"]:
            from crewloom_core.db.shared_updates import follow_approved_import
            follow_approved_import(ctx, proposal_id)
        status = "APPROVED"
    ctx.db.execute("""
        UPDATE core.change_proposals SET status = %s, resulting_revision = %s, resolved_by = %s,
            resolved_at = clock_timestamp(), review_comment = %s WHERE pool_id = %s AND proposal_id = %s
    """, (status, resulting, approved_by or ctx.actor, payload.review_comment, ctx.pool_id, proposal_id))
    _event(ctx, proposal.target_node_id, revision=resulting, proposal_id=proposal_id)
    return read_proposal(ctx, proposal_id)


def replay_node(ctx, saved, *, include_archived=False):
    current = read_node(ctx, saved["node_id"], saved["revision"], include_archived=include_archived)
    return s.KnowledgeNodeView.model_validate(saved).model_copy(update={
        "content": current.content, "shared_source": current.shared_source
    })


def replay_proposal(ctx, saved):
    current = read_proposal(ctx, saved["proposal_id"])
    return s.ProposalResponse.model_validate(saved | {
        "effective_policy_mode": current.effective_policy_mode,
        "min_role": current.min_role, "proposed_content": current.proposed_content
    })


def shared_reference(payload):
    """ORG_SHARED uses '<pool UUID>/<node ID>' and a positive integer source_revision."""
    pool, separator, node_id = payload.source_reference.partition("/")
    try:
        pool_id, revision = UUID(pool), int(payload.source_revision)
        if not separator or not node_id or revision < 1 or revision > 2**31 - 1:
            raise ValueError
    except ValueError:
        raise DomainError(422, s.ErrorCode.VALIDATION_ERROR, "Expected a source pool/node and positive revision") from None
    return pool_id, node_id, revision


def _target_id(prefix, suffix):
    result = prefix + suffix
    if len(result) > 128:
        raise DomainError(422, s.ErrorCode.VALIDATION_ERROR, "The prefixed node ID exceeds 128 characters")
    return result


def _document_content(text, fallback_title):
    title = next((line.lstrip("#").strip() for line in text.splitlines() if line.startswith("# ")), "")
    return s.KnowledgeContent(title=title or fallback_title, content_markdown=text)


def _local_shared_content(ctx, source_pool, source_node, prefix, original):
    """Only verified copies refer to the same entity across pool namespaces."""
    content = s.KnowledgeContent.model_validate(original)
    ids = _reference_ids(content)
    if not ids:
        return content
    rows = ctx.db.execute("""
        SELECT DISTINCT ON (l.source_node_id) l.source_node_id, dest.node_id
        FROM core.org_shared_links l
        JOIN core.node_visibility dest ON (dest.pool_id,dest.node_id,dest.current_revision)
            = (l.destination_pool_id,l.destination_node_id,l.destination_revision)
        JOIN core.node_visibility src ON (src.pool_id,src.node_id) = (l.source_pool_id,l.source_node_id)
        WHERE l.destination_pool_id = %s AND l.source_pool_id = %s AND l.source_node_id = ANY(%s)
            AND NOT dest.archived AND NOT src.archived AND dest.min_role = ANY(%s) AND src.min_role = ANY(%s)
        ORDER BY l.source_node_id, (dest.node_id = %s || l.source_node_id) DESC, dest.node_id
    """, (ctx.pool_id, source_pool, list(ids), _roles(ctx),
          [role.value for role in s.RoleEnum if role_allows(ctx.other_role, role)], prefix))
    targets = dict(rows.fetchall())
    targets[source_node] = prefix + source_node
    required = {r.target_node_id for r in content.relations if r.relation_type == "REQUIRES_CONTRACT"}
    if content.flow_transitions:
        for branch in content.flow_transitions.next_branches:
            if branch.contract_node_id:
                required.update((branch.contract_node_id, branch.target_uf_node_id))
    if required.difference(targets):
        raise DomainError(409, s.ErrorCode.REAPPROVAL_REQUIRED,
                          "The document requires a shared dependency that has no accessible local copy")
    return _map_references(content, targets)


def _verify_shared_dependencies(ctx, proposal_id, destination, proposed_content):
    source_pool, source_node, raw = ctx.db.execute("""
        SELECT l.source_pool_id, l.source_node_id, r.content FROM core.proposal_shared_sources l
        JOIN core.node_revisions r ON (r.pool_id,r.node_id,r.revision_number)
            = (l.source_pool_id,l.source_node_id,l.source_revision)
        WHERE l.proposal_id = %s
    """, (proposal_id,)).fetchone()
    mapped = _local_shared_content(ctx, source_pool, source_node, destination.removesuffix(source_node), raw)
    if mapped != proposed_content:
        raise DomainError(409, s.ErrorCode.REAPPROVAL_REQUIRED, "Shared document references changed since intake")


def _shared_import(ctx, payload, *, automatic=False):
    source_pool, source_node, revision = shared_reference(payload)
    if source_pool == ctx.pool_id:
        raise DomainError(422, s.ErrorCode.VALIDATION_ERROR, "A shared source must belong to another pool")
    row = ctx.db.execute("""
        SELECT k.node_type, k.min_role, r.content
        FROM core.node_visibility k JOIN core.node_revisions r USING (pool_id, node_id)
        WHERE k.pool_id = %s AND k.node_id = %s AND r.revision_number = %s AND NOT k.archived
    """, (source_pool, source_node, revision)).fetchone()
    if not row or not row[1] or not role_allows(ctx.other_role, row[1]) or not role_allows(ctx.role, row[1]):
        raise missing()
    node_type, minimum, content = row
    destination = _target_id(payload.requested_node_prefix, source_node)
    target = _metadata(ctx, destination)
    allow_auto = True
    if target:
        prior = ctx.db.execute("""
            SELECT source_pool_id, source_node_id FROM core.org_shared_links
            WHERE destination_pool_id = %s AND destination_node_id = %s ORDER BY destination_revision DESC LIMIT 1
        """, (ctx.pool_id, destination)).fetchone()
        if prior != (source_pool, source_node):
            raise conflict("The destination already belongs to another document")
    mapped = _local_shared_content(ctx, source_pool, source_node, payload.requested_node_prefix, content)
    if automatic:
        if not target:
            raise missing()
        local, linked = ctx.db.execute("""
            SELECT r.content, EXISTS (SELECT FROM core.org_shared_links l WHERE
                (l.destination_pool_id,l.destination_node_id,l.destination_revision)=(r.pool_id,r.node_id,r.revision_number))
            FROM core.node_revisions r WHERE (r.pool_id,r.node_id,r.revision_number)=(%s,%s,%s)
        """, (ctx.pool_id, destination, target[0])).fetchone()
        if mapped.model_dump(mode="json") == local:
            return None
        # A local edit after import requires the copy's reviewer to reconcile the two versions.
        allow_auto = linked
    proposal = propose(ctx, s.ChangeProposalRequest(
        operation="UPDATE_NODE" if target else "CREATE_NODE", target_node_id=destination,
        base_revision=target[0] if target else 0, node_type=node_type, min_role=minimum,
        proposed_content=mapped,
        change_reason="Update from organization source" if automatic else "Import a versioned organization document",
    ), shared_source=(source_pool, source_node, revision, content["title"], s.canonical_hash(content)),
       follow_source=not automatic, allow_auto=allow_auto)
    return proposal.proposal_id


def _artifact_text(ctx, artifact_id, **scope):
    from crewloom_core.db.artifacts import sanitized_text
    return sanitized_text(ctx, artifact_id, **scope)


def _artifact_sources(ctx, artifact_id):
    # Capture prior document bindings before this import registers its own target.
    rows = ctx.db.execute("""
        SELECT n.node_id, COALESCE(n.min_role,d.min_role)
        FROM core.artifact_catalog a JOIN core.artifact_documents d USING (artifact_id)
        LEFT JOIN core.node_visibility n ON n.pool_id=a.pool_id AND n.node_id=d.node_id
        WHERE a.pool_id=%s AND a.artifact_id=%s
    """, (ctx.pool_id, artifact_id)).fetchall()
    return [node_id for node_id, _ in rows if node_id], [role for _, role in rows]


def _markdown_import(ctx, payload):
    destination = _target_id(payload.requested_node_prefix, "1")
    target = _metadata(ctx, destination)
    if target and not ctx.db.execute("""
        SELECT 1 FROM core.knowledge_imports i JOIN core.change_proposals p
            ON p.pool_id = i.pool_id AND i.proposal_ids ? p.proposal_id::text
        WHERE i.pool_id=%s AND i.source_kind='MARKDOWN' AND i.requested_node_prefix=%s
            AND p.target_node_id=%s AND p.status='APPROVED' LIMIT 1
    """, (ctx.pool_id, payload.requested_node_prefix, destination)).fetchone():
        raise conflict("The destination already belongs to another document")
    sources, roles = _artifact_sources(ctx, payload.source_reference)
    text = _artifact_text(ctx, payload.source_reference, target_node_id=destination)
    return propose(ctx, s.ChangeProposalRequest(
        operation="UPDATE_NODE" if target else "CREATE_NODE", target_node_id=destination,
        base_revision=target[0] if target else 0, node_type=target[2] if target else "PRD",
        min_role=_maximum_role([ctx.role, *roles]), source_node_ids=sources,
        proposed_content=_document_content(text, payload.source_reference),
        change_reason=f"Import Markdown revision {payload.source_revision}",
    )).proposal_id


def _repo_file(ctx, payload, item, commit):
    common = dict(file_path=item.file_path, source_commit_sha=commit, target_node_id=item.target_node_id,
                  base_revision=item.base_revision)
    target = _metadata(ctx, item.target_node_id)
    observed = target[0] if target else 0
    minimum = _maximum_role([item.min_role.value, target[1] if target else "GUEST"])
    if not role_allows(ctx.role, minimum):
        raise missing()
    if observed != item.base_revision:
        return s.ImportFileProposalItem(**common, status="CONFLICT", error_code=s.ErrorCode.REVISION_CONFLICT,
                                        observed_revision=observed), minimum
    artifact_id = item.content_artifact_id
    try:
        if not artifact_id:
            resolver = getattr(ctx.request.app.state, "import_file_artifact", None)
            if resolver is None:
                raise DomainError(503, s.ErrorCode.CAPABILITY_UNAVAILABLE, "Repository content adapter unavailable")
            artifact_id = resolver(ctx, payload.source_reference, commit, item.file_path)
        sources, roles = _artifact_sources(ctx, artifact_id)
        minimum = _maximum_role([minimum, *roles])
        with ctx.db.transaction():
            try:
                text = _artifact_text(ctx, artifact_id, repository_id=payload.source_reference,
                                      commit_sha=commit, target_node_id=item.target_node_id)
            except DomainError as exc:
                if exc.code != s.ErrorCode.SECRET_REVIEW_REQUIRED:
                    raise
                # Quarantine is a recorded scan outcome and belongs to this intake.
                return s.ImportFileProposalItem(**common, status="ERROR", error_code=exc.code,
                                                error_message=str(exc)), minimum
            proposal = propose(ctx, s.ChangeProposalRequest(
                operation=item.operation, target_node_id=item.target_node_id, base_revision=item.base_revision,
                node_type=item.node_type, min_role=minimum, source_node_ids=sources,
                proposed_content=_document_content(text, item.file_path),
                change_reason=f"Import {item.file_path} at {commit}",
            ))
    except DomainError as exc:
        return s.ImportFileProposalItem(**common, status="ERROR", error_code=exc.code,
                                        error_message=str(exc)), minimum
    return s.ImportFileProposalItem(**common, status="PROPOSED", proposal_id=proposal.proposal_id,
                                    resulting_revision=proposal.resulting_revision), minimum


def _repo_import(ctx, payload):
    exists = ctx.db.execute("SELECT 1 FROM core.repositories WHERE pool_id=%s AND repository_id=%s",
                            (ctx.pool_id, payload.source_reference)).fetchone()
    if not exists:
        raise missing()
    commit, files = payload.source_commit_sha, payload.files
    if not files:
        resolver = getattr(ctx.request.app.state, "import_repository_files", None)
        if resolver is None:
            raise DomainError(503, s.ErrorCode.CAPABILITY_UNAVAILABLE, "Repository listing adapter unavailable")
        commit, files = resolver(ctx, payload)
        manifest = s.ImportRequest.model_validate(payload.model_dump() | {"source_commit_sha": commit, "files": files})
        commit, files = manifest.source_commit_sha, manifest.files
    results, minimums = [], {}
    for item in files:
        result, minimum = _repo_file(ctx, payload, item, commit)
        results.append(result)
        minimums[item.file_path] = minimum
    return commit, results, minimums


def create_import(ctx, payload):
    results, ids, minimums = [], [], {}
    commit = payload.source_commit_sha
    state = "PROPOSALS_READY"
    if payload.source_kind == "REPOSITORY":
        commit, results, minimums = _repo_import(ctx, payload)
        ids = [r.proposal_id for r in results if r.proposal_id]
        if results and all(r.status == "ERROR" for r in results):
            state = ("QUARANTINED" if any(r.error_code == s.ErrorCode.SECRET_REVIEW_REQUIRED for r in results)
                     else "FAILED")
    elif payload.source_kind == "ORG_SHARED":
        ids = [_shared_import(ctx, payload)]
    else:
        try:
            ids = [_markdown_import(ctx, payload)]
        except DomainError as exc:
            if exc.code != s.ErrorCode.SECRET_REVIEW_REQUIRED:
                raise
            state = "QUARANTINED"
    report_id = None
    if payload.source_kind == "MARKDOWN":
        report = ctx.db.execute("""
            SELECT r.report_id FROM core.redaction_reports r JOIN core.artifact_catalog a USING (artifact_id)
            WHERE a.pool_id=%s AND a.artifact_id=%s ORDER BY r.created_at DESC LIMIT 1
        """, (ctx.pool_id, payload.source_reference)).fetchone()
        if report:
            report_id = report[0]
    row = ctx.db.execute("""
        INSERT INTO core.knowledge_imports (pool_id,source_kind,source_reference,source_revision,
            requested_node_prefix,created_by,source_commit_sha,file_results,file_min_roles,state,proposal_ids,
            redaction_report_id)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING import_id
    """, (ctx.pool_id, payload.source_kind, payload.source_reference, payload.source_revision,
          payload.requested_node_prefix, ctx.actor, commit, Jsonb([r.model_dump(mode="json") for r in results]),
          Jsonb(minimums), state, Jsonb([str(pid) for pid in ids]), report_id)).fetchone()
    return s.ImportView(import_id=row[0], state=state, proposal_ids=ids, file_results=results,
                        redaction_report_id=report_id)


def read_import(ctx, import_id):
    row = ctx.db.execute("""
        SELECT state, proposal_ids, file_results, file_min_roles, redaction_report_id, created_by
        FROM core.knowledge_imports WHERE pool_id = %s AND import_id = %s
    """, (ctx.pool_id, import_id)).fetchone()
    if row is None:
        raise missing()
    state, ids, results, minimums, report, author = row
    if not ids and author != ctx.actor:
        raise missing()
    proposals = {pid: read_proposal(ctx, pid) for pid in ids}
    items = []
    for saved in results:
        if not role_allows(ctx.role, minimums[saved["file_path"]]):
            raise missing()
        _metadata(ctx, saved["target_node_id"])
        item = s.ImportFileProposalItem.model_validate(saved)
        if item.proposal_id:
            item.resulting_revision = proposals[str(item.proposal_id)].resulting_revision
        items.append(item)
    return s.ImportView(import_id=import_id, state=state, proposal_ids=ids, file_results=items,
                        redaction_report_id=report)
