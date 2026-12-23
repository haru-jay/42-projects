"""Pool-scoped compilation, immutable snapshots and confirmed development sessions."""
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from crewloom_core.api.access import DomainError, role_allows
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db.knowledge import conflict, missing, visible_content
from crewloom_core.redactor import redact_json, redact_text


def binding_manifest(pool_id, task_id, requirements_revision, revisions):
    return {
        "schema_version": 2, "pool_id": str(pool_id), "task_node_id": task_id,
        "requirements_revision": requirements_revision,
        "bindings": [{"node_id": node_id, "revision": revisions[node_id]} for node_id in sorted(revisions)],
    }


def _required_forbidden():
    return DomainError(403, s.ErrorCode.REQUIRED_CONTEXT_FORBIDDEN, "Required context is unavailable")


def _safe_identifier(value):
    # Rewriting an ID would change the fact to which the manifest or session refers.
    if value is not None and redact_text(value) != value:
        raise DomainError(403, s.ErrorCode.SECRET_REVIEW_REQUIRED, "Context requires secret review")


def task_requirements(ctx, task_id):
    row = ctx.db.execute("""
        SELECT r.requirements_revision, r.state, n.min_role
        FROM core.tasks t JOIN core.node_visibility n
            ON n.pool_id=t.pool_id AND n.node_id=t.task_node_id
        JOIN core.task_requirement_revisions r ON (r.pool_id,r.task_node_id,r.requirements_revision)
            = (t.pool_id,t.task_node_id,t.current_requirements_revision)
        WHERE t.pool_id=%s AND t.task_node_id=%s AND NOT n.archived AND t.lifecycle <> 'ARCHIVED'
    """, (ctx.pool_id, task_id)).fetchone()
    if row is None or not role_allows(ctx.role, row[2]):
        raise missing()
    return row[:2]


def _visible_nodes(ctx, ids):
    if not ids:
        return {}
    rows = ctx.db.execute("""
        SELECT n.node_id, n.node_type, n.current_revision, r.content, n.min_role
        FROM core.node_visibility n JOIN core.node_revisions r
            ON (n.pool_id,n.node_id,n.current_revision)=(r.pool_id,r.node_id,r.revision_number)
        WHERE n.pool_id=%s AND n.node_id=ANY(%s) AND NOT n.archived
    """, (ctx.pool_id, list(ids)))
    return {
        node_id: (kind, revision, s.KnowledgeContent.model_validate(content))
        for node_id, kind, revision, content, min_role in rows if role_allows(ctx.role, min_role)
    }


def binding_nodes(ctx, task_id, requirements_revision):
    pending = {row[0] for row in ctx.db.execute("""
        SELECT node_id FROM core.task_requirement_items
        WHERE pool_id=%s AND task_node_id=%s AND requirements_revision=%s
    """, (ctx.pool_id, task_id, requirements_revision))}
    bindings = {}
    while pending:
        nodes = _visible_nodes(ctx, pending)
        if pending != nodes.keys():
            raise _required_forbidden()
        bindings.update(nodes)
        children = set()
        for _, _, content in nodes.values():
            children.update(r.target_node_id for r in content.relations if r.relation_type == "REQUIRES_CONTRACT")
            if content.flow_transitions:
                children.update(b.contract_node_id for b in content.flow_transitions.next_branches if b.contract_node_id)
        pending = children - bindings.keys()
    return bindings


def _snapshot(ctx, node_id, node, binding):
    kind, revision, content = node
    _safe_identifier(node_id)
    visible = visible_content(ctx, content)
    for relation in visible.relations:
        _safe_identifier(relation.target_node_id)
    for criterion in visible.acceptance_criteria:
        _safe_identifier(criterion.criterion_id)
    if visible.flow_transitions:
        for branch in visible.flow_transitions.next_branches:
            _safe_identifier(branch.target_uf_node_id)
            _safe_identifier(branch.contract_node_id)
    safe = redact_json(visible.model_dump(mode="json"))
    return s.LockedKnowledgeItem(
        node_id=node_id, node_type=kind, locked_revision=revision, binding=binding,
        inclusion_reason="TASK_REQUIREMENT" if binding else "REFERENCE", content=safe,
    )


def _hash_items(items):
    # The caller orders by Python Unicode code points, independent of database collation.
    return s.canonical_hash([item.model_dump(mode="json") for item in items])


def _issue(ctx, payload, supersedes=None):
    _safe_identifier(payload.task_node_id)
    _safe_identifier(payload.session_id)
    revision, state = task_requirements(ctx, payload.task_node_id)
    bindings = binding_nodes(ctx, payload.task_node_id, revision)
    requested = set(payload.reference_node_ids)
    references = _visible_nodes(ctx, requested - bindings.keys())
    nodes = bindings | references
    items = [_snapshot(ctx, key, nodes[key], key in bindings) for key in sorted(nodes)]
    manifest = binding_manifest(ctx.pool_id, payload.task_node_id, revision, {k: v[1] for k, v in bindings.items()})
    manifest_hash = s.canonical_hash(manifest)
    content_hash = _hash_items(items)
    pack_id, compiled_at = ctx.db.execute("""
        INSERT INTO core.context_packs (pool_id, task_node_id, session_id, pack_purpose, actor_user_id,
            supersedes_pack_id, requirements_revision, requirements_state, binding_manifest_hash,
            content_hash, manifest, reference_node_ids)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING pack_id, compiled_at
    """, (ctx.pool_id, payload.task_node_id, payload.session_id, payload.pack_purpose, ctx.actor,
          supersedes, revision, state, manifest_hash, content_hash, Jsonb(manifest),
          sorted(requested.intersection(nodes)))).fetchone()
    with ctx.db.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO core.context_pack_items
                (pool_id, task_node_id, pack_id, node_id, locked_revision, binding, inclusion_reason, snapshot)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
        """, [(ctx.pool_id, payload.task_node_id, pack_id, i.node_id, i.locked_revision,
               i.binding, i.inclusion_reason, Jsonb(i.model_dump(mode="json"))) for i in items])
    return s.ContextPackResponse(
        pack_id=pack_id, pool_id=ctx.pool_id, supersedes_pack_id=supersedes, task_node_id=payload.task_node_id,
        session_id=payload.session_id, pack_purpose=payload.pack_purpose, requirements_revision=revision,
        requirements_state=state, binding_manifest_hash=manifest_hash, content_hash=content_hash,
        locked_items=items, compiled_at=compiled_at,
    )


def _pointer(ctx, task_id, session_id):
    return ctx.db.execute("""
        SELECT pack_id, actor_user_id FROM core.session_current_packs
        WHERE pool_id=%s AND task_node_id=%s AND session_id=%s
    """, (ctx.pool_id, task_id, session_id)).fetchone()


def compile_pack(ctx, payload: s.ContextPackCompileRequest):
    if payload.session_id is not None:
        existing = _pointer(ctx, payload.task_node_id, payload.session_id)
        if existing and existing[1] != ctx.actor:
            raise missing()
        if existing and payload.pack_purpose == "DEVELOPMENT":
            task_requirements(ctx, payload.task_node_id)
            raise conflict("A development pack is already confirmed for this session")
        if not existing:
            if payload.pack_purpose != "DEVELOPMENT":
                raise missing()
            # The caller holds the pool write lock through creation. Activity
            # addresses sessions without a task ID, so a new pointer must have
            # a free session ID across the pool.
            claimed = ctx.db.execute("""
                SELECT 1 FROM core.session_current_packs WHERE pool_id=%s AND session_id=%s LIMIT 1
            """, (ctx.pool_id, payload.session_id)).fetchone()
            if claimed:
                raise missing()
    pack = _issue(ctx, payload)
    if pack.pack_purpose == "DEVELOPMENT":
        ctx.db.execute("""
            INSERT INTO core.session_current_packs (pool_id,task_node_id,session_id,actor_user_id,pack_id)
            VALUES (%s,%s,%s,%s,%s)
        """, (ctx.pool_id, pack.task_node_id, pack.session_id, ctx.actor, pack.pack_id))
    return pack


def _header(ctx, pack_id):
    with ctx.db.cursor(row_factory=dict_row) as cursor:
        header = cursor.execute("""
            SELECT pack_id, pool_id, task_node_id, session_id, pack_purpose, supersedes_pack_id,
                   requirements_revision, requirements_state, binding_manifest_hash, compiled_at
            FROM core.context_packs WHERE pool_id=%s AND pack_id=%s AND actor_user_id=%s
        """, (ctx.pool_id, pack_id, ctx.actor)).fetchone()
    if header is None:
        raise missing()
    task_requirements(ctx, header["task_node_id"])
    return header


def _visible_items(ctx, pack_id):
    rows = ctx.db.execute("""
        SELECT i.snapshot, i.binding, n.min_role, n.archived, n.current_revision
        FROM core.context_pack_items i JOIN core.node_visibility n USING (pool_id,node_id)
        WHERE i.pool_id=%s AND i.pack_id=%s
    """, (ctx.pool_id, pack_id)).fetchall()
    items, reference_changes = [], []
    for snapshot, binding, min_role, archived, revision in rows:
        if archived or not role_allows(ctx.role, min_role):
            if binding:
                raise _required_forbidden()
            continue
        item = s.LockedKnowledgeItem.model_validate(snapshot)
        item.content = visible_content(ctx, item.content)
        items.append(item)
        if not binding and item.locked_revision != revision:
            reference_changes.append(s.NodeRevisionRef(node_id=item.node_id, revision=revision))
    return sorted(items, key=lambda i: i.node_id), sorted(reference_changes, key=lambda i: i.node_id)


def read_pack(ctx, pack_id: UUID):
    header = _header(ctx, pack_id)
    items, _ = _visible_items(ctx, pack_id)
    return s.ContextPackResponse(**header, locked_items=items, content_hash=_hash_items(items))


def pack_status(ctx, pack_id: UUID):
    header = _header(ctx, pack_id)
    _, changes = _visible_items(ctx, pack_id)
    task_id = header["task_node_id"]
    revision, _ = task_requirements(ctx, task_id)
    bindings = binding_nodes(ctx, task_id, revision)
    manifest = binding_manifest(ctx.pool_id, task_id, revision, {k: v[1] for k, v in bindings.items()})
    current = s.canonical_hash(manifest) == header["binding_manifest_hash"]
    return s.ContextStatusView(pack_id=pack_id, evaluated_at_pool_revision=ctx.pool_revision, binding_current=current,
                               reference_changes=changes, blocking_reasons=[] if current else ["MANIFEST_CHANGED"])


def refresh_pack(ctx, pack_id: UUID, session_id):
    old = read_pack(ctx, pack_id)
    if old.session_id != session_id:
        raise missing()
    if old.pack_purpose == "DEVELOPMENT" and _pointer(ctx, old.task_node_id, session_id) != (pack_id, ctx.actor):
        raise conflict("The confirmed pack has changed")
    refs, = ctx.db.execute("SELECT reference_node_ids FROM core.context_packs WHERE pool_id=%s AND pack_id=%s",
                           (ctx.pool_id, pack_id)).fetchone()
    request = s.ContextPackCompileRequest(task_node_id=old.task_node_id, session_id=session_id,
                                          pack_purpose=old.pack_purpose, reference_node_ids=refs)
    return _issue(ctx, request, supersedes=pack_id)


def restore_pack(ctx, query: s.ContextPackRestoreQuery):
    pointer = _pointer(ctx, query.task_node_id, query.session_id)
    if not pointer or pointer[1] != ctx.actor:
        raise missing()
    return read_pack(ctx, pointer[0])


def confirm_transition(ctx, payload: s.ContextPackTransitionRequest):
    expected = read_pack(ctx, payload.expected_pack_id)
    candidate = read_pack(ctx, payload.pack_id)
    for pack in (expected, candidate):
        if (pack.task_node_id, pack.session_id, pack.pack_purpose) != (
            payload.task_node_id, payload.session_id, "DEVELOPMENT"
        ):
            raise missing()
    if candidate.supersedes_pack_id != expected.pack_id:
        raise conflict("The candidate does not supersede the expected pack")
    changed = ctx.db.execute("""
        UPDATE core.session_current_packs SET pack_id=%s
        WHERE pool_id=%s AND task_node_id=%s AND session_id=%s AND actor_user_id=%s AND pack_id=%s
    """, (candidate.pack_id, ctx.pool_id, payload.task_node_id, payload.session_id, ctx.actor, expected.pack_id))
    if changed.rowcount != 1:
        raise conflict("The confirmed pack has changed")
    return candidate
