"""Project authorized knowledge, planning and execution facts at the pool's read epoch."""

import ast
from collections import defaultdict, deque
from dataclasses import dataclass, field
import math
import re
import sys

from psycopg.types.json import Jsonb

from crewloom_core.api.access import DomainError, missing
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import knowledge, merges, packs, reviews, runs, tasks, verification


def _readable(reader, ctx, identifier):
    if identifier is None:
        return None
    try:
        return reader(ctx, identifier)
    except DomainError as exc:
        if exc.status not in (403, 404):
            raise
        return None


def _current_plan(ctx, task_id):
    row = ctx.db.execute(
        """
        SELECT p.plan_id FROM core.verification_plans p
        LEFT JOIN core.task_approved_plans a USING(pool_id,task_node_id,plan_id)
        WHERE p.pool_id=%s AND p.task_node_id=%s
        ORDER BY (a.plan_id IS NOT NULL) DESC,p.created_at DESC,p.plan_id LIMIT 1
    """,
        (ctx.pool_id, task_id),
    ).fetchone()
    return _readable(verification.read_plan, ctx, row[0]) if row else None


def _board_item(ctx, task):
    task_id = task.task_node_id
    requirements = _readable(tasks.requirements, ctx, task_id)
    req_state = requirements.state if requirements else "DRAFT"
    plan = _current_plan(ctx, task_id)
    active_id, review_id, pack_id = ctx.db.execute(
        """
        SELECT t.active_run_id,
          (SELECT review_id FROM core.review_packages WHERE pool_id=t.pool_id AND task_node_id=t.task_node_id
           ORDER BY review_round DESC LIMIT 1),
          (SELECT p.pack_id FROM core.session_current_packs p JOIN core.context_packs c USING(pack_id)
           WHERE p.pool_id=t.pool_id AND p.task_node_id=t.task_node_id AND p.actor_user_id=%s
           ORDER BY c.compiled_at DESC,p.pack_id LIMIT 1)
        FROM core.tasks t WHERE t.pool_id=%s AND t.task_node_id=%s
    """,
        (ctx.actor, ctx.pool_id, task_id),
    ).fetchone()
    context = _readable(packs.pack_status, ctx, pack_id)
    context_state = "MISSING"
    if context:
        context_state = "CURRENT" if context.binding_current else "STALE"
    elif pack_id or not requirements:
        context_state = "ACCESS_BLOCKED"
    criteria = set()
    current_manifest = None
    if requirements and task.lifecycle != "ARCHIVED":
        try:
            binding = packs.binding_nodes(ctx, task_id, requirements.requirements_revision)
            criteria = {
                (node_id, c.criterion_id, c.description)
                for node_id, (_, _, content) in binding.items()
                for c in content.acceptance_criteria
            }
            current_manifest = s.canonical_hash(
                packs.binding_manifest(
                    ctx.pool_id,
                    task_id,
                    requirements.requirements_revision,
                    {node_id: node[1] for node_id, node in binding.items()},
                )
            )
        except DomainError as exc:
            if exc.status != 403:
                raise
            context_state = "ACCESS_BLOCKED"

    review = _readable(reviews.read_review, ctx, review_id)
    run = _readable(runs.read_run, ctx, active_id)
    reasons = list(review.invalidation_reasons) if review else []
    state = "UNVERIFIED"
    stamp = review.original_verification_stamp if review else None
    if run and run.status == "COMPLETED":
        stamp = runs.read_stamp(ctx, run.run_id)
        state = "VERIFIED"
        try:
            current_plan = runs.ensure_current(ctx, run.run_id)
            runs.ensure_environment(ctx, stamp, current_plan)
            merges.check_target_head(ctx, stamp)
        except DomainError as exc:
            if exc.status not in (403, 404, 409):
                raise
            state = "OBSOLETE"
            reasons.append(exc.code.value)
    elif run and run.status == "FAILED":
        state = "FAILED"
    elif stamp:
        state = "OBSOLETE"
    if stamp and current_manifest and stamp.binding_manifest_hash != current_manifest:
        # A confirmed refresh starts a new, as-yet unverified specification.
        # Keep the old stamp and review decision available in their own projections.
        if not run or run.status == "COMPLETED":
            state = "UNVERIFIED" if context_state == "CURRENT" else "OBSOLETE"
        reasons.append("MANIFEST_CHANGED")
    if task.lifecycle in ("ARCHIVED", "DONE"):
        reasons.append("TASK_CLOSED")
    if not plan or plan.state != "APPROVED" or plan.missing_requirements or req_state != "APPROVED":
        reasons.append("PLAN_NOT_READY")
    elif not review:
        reasons.append(
            "HUMAN_APPROVAL_REQUIRED" if state == "VERIFIED" else "CANDIDATE_VERIFICATION_REQUIRED"
        )
    if context_state == "ACCESS_BLOCKED":
        reasons.append("REQUIRED_CONTEXT_FORBIDDEN")
    verified = set()
    if stamp and criteria:
        evidence_plan = _readable(verification.read_plan, ctx, stamp.plan_id)
        passed = {check.check_id for check in stamp.checks if check.outcome == "PASSED"}
        if evidence_plan:
            checks = {
                (c.node_id, c.criterion_id) for c in evidence_plan.definition.checks if c.check_id in passed
            }
            pinned = _readable(packs._visible_items, ctx, stamp.context_pack_id)
            if pinned:
                verified = {
                    (item.node_id, c.criterion_id, c.description)
                    for item in pinned[0]
                    if item.binding
                    for c in item.content.acceptance_criteria
                    if (item.node_id, c.criterion_id) in checks
                }
    return s.TaskBoardItem(
        **task.model_dump(
            include={
                "task_node_id",
                "title",
                "work_kind",
                "assignees",
                "due_date",
                "milestone_id",
                "lifecycle",
            }
        ),
        context_status=context_state,
        requirements_state=req_state,
        plan_status=plan.state if plan else "MISSING",
        active_run_status=run.status if run else None,
        verification_state=state,
        review_decision=review.decision if review else "NONE",
        approval_valid=bool(review and review.approval_valid),
        merge_eligible=bool(review and review.integration_ready and not reasons),
        verified_criteria=len(criteria & verified),
        required_criteria=len(criteria),
        blocking_reasons=list(dict.fromkeys(reasons)),
    )


def task_board(ctx):
    return s.TaskBoardView(
        pool_id=ctx.pool_id,
        evaluated_at_pool_revision=ctx.pool_revision,
        tasks=[_board_item(ctx, task) for task in tasks._tasks(ctx)],
    )


@dataclass
class Graph:
    nodes: dict[str, s.GraphNodeView]
    tasks: dict[str, s.TaskView]
    edges: list[s.GraphEdgeView]
    coverage: str = "SEMANTIC_ONLY"
    commit: str | None = None
    extractor: str | None = None
    locations: dict[str, str] = field(default_factory=dict)

    def neighbors(self, node_id):
        for edge in self.edges:
            if edge.source_node_id == node_id:
                yield edge.target_node_id, edge
            elif edge.target_node_id == node_id:
                yield edge.source_node_id, edge


def _graph(ctx):
    task_map = {t.task_node_id: t for t in tasks._tasks(ctx) if t.lifecycle != "ARCHIVED"}
    nodes = {}
    for node_id, kind, revision, title in ctx.db.execute(
        """
        SELECT n.node_id,n.node_type,n.current_revision,r.content->>'title'
        FROM core.node_visibility n JOIN core.node_revisions r
          ON (r.pool_id,r.node_id,r.revision_number)=(n.pool_id,n.node_id,n.current_revision)
        WHERE n.pool_id=%s AND NOT n.archived AND n.min_role=ANY(%s)
        ORDER BY n.node_id
    """,
        (ctx.pool_id, knowledge._roles(ctx)),
    ):
        if kind != "TASK" or node_id in task_map:
            nodes[node_id] = s.GraphNodeView(
                node_id=node_id,
                node_type=kind,
                revision=revision,
                title=title,
                assignees=task_map[node_id].assignees if kind == "TASK" else [],
            )
    edges = []
    allowed = list(nodes)
    for source, target, relation in ctx.db.execute(
        """
        SELECT DISTINCT source_node_id,target_node_id,relation_type FROM core.graph_edges
        WHERE pool_id=%s AND source_node_id=ANY(%s) AND target_node_id=ANY(%s)
          AND (branch_destination IS NULL OR branch_destination=ANY(%s))
          AND (pack_owner IS NULL OR pack_owner=%s) ORDER BY 1,2,3
    """,
        (ctx.pool_id, allowed, allowed, allowed, ctx.actor),
    ):
        edges.append(
            s.GraphEdgeView(
                source_node_id=source,
                target_node_id=target,
                relation_type=relation,
                provenance="EXPLICIT",
                confidence=1,
            )
        )
    return Graph(nodes, task_map, edges)


def knowledge_graph(ctx, *, node_ids=None, limit=200):
    graph = _graph(ctx)
    _code_evidence(ctx, graph)
    wanted = set(node_ids) if node_ids is not None else graph.nodes.keys()
    selected = [node for node in graph.nodes.values() if node.node_id in wanted]
    ids = {node.node_id for node in selected[:limit]}
    edges = [edge for edge in graph.edges if edge.source_node_id in ids and edge.target_node_id in ids]
    rows = ctx.db.execute(
        """
        SELECT r.created_at,r.author_snapshot->>'display_name',r.node_id,r.revision_number,r.change_reason
        FROM core.node_revisions r JOIN core.node_visibility n USING(pool_id,node_id)
        WHERE r.pool_id=%s AND r.node_id=ANY(%s) AND NOT n.archived AND n.min_role=ANY(%s)
        ORDER BY r.created_at DESC,r.node_id,r.revision_number DESC LIMIT %s
    """,
        (ctx.pool_id, list(ids - graph.locations.keys()), knowledge._roles(ctx), limit + 1),
    ).fetchall()
    timeline = [
        s.TimelineEntry(
            occurred_at=at, actor_display_name=author, node_id=node_id, revision=rev, summary=reason
        )
        for at, author, node_id, rev, reason in rows[:limit]
    ]
    has_code = bool(ids & graph.locations.keys())
    return s.KnowledgeGraphView(
        nodes=selected[:limit],
        edges=edges[:limit],
        timeline=timeline,
        coverage=graph.coverage if has_code else "SEMANTIC_ONLY",
        source_commit_sha=graph.commit if has_code else None,
        extractor_version=graph.extractor if has_code else None,
        truncated=any(len(items) > limit for items in (selected, edges, rows)),
    )


def userflow_context(ctx, node_id):
    node = knowledge.read_node(ctx, node_id)
    if node.node_type != "USERFLOW":
        raise missing()
    graph = _graph(ctx)
    incoming = [
        s.NodeRevisionRef(node_id=edge.source_node_id, revision=graph.nodes[edge.source_node_id].revision)
        for edge in graph.edges
        if edge.target_node_id == node_id and edge.relation_type == "FLOWS_TO"
    ]
    return s.UserFlowContextView(
        current=node, incoming=incoming, outgoing=node.content.flow_transitions or s.FlowTransitions()
    )


def _drilldown(graph, flow):
    adjacent = {node_id for node_id, _ in graph.neighbors(flow)}
    specs = {i for i in adjacent if graph.nodes[i].node_type in {"REQ", "FEATURE", "CONTRACT"}}
    related = adjacent.copy()
    for spec in specs:
        related.update(
            n for n, _ in graph.neighbors(spec) if graph.nodes[n].node_type in {"TASK", "CODE_ENTITY"}
        )
    task_items = [graph.tasks[n] for n in sorted(related & graph.tasks.keys())]
    for task in task_items:
        related.update(n for n, _ in graph.neighbors(task.task_node_id) if n in graph.locations)
    grouped = defaultdict(list)
    for node_id in sorted(specs):
        node = graph.nodes[node_id]
        grouped[node.node_type].append(node)
    return s.CanvasDrilldown(
        requirements=grouped["REQ"],
        features=grouped["FEATURE"],
        contracts=grouped["CONTRACT"],
        code_locations=sorted({graph.locations[i] for i in related & graph.locations.keys()}),
        tasks=task_items,
    )


def canvas(ctx):
    graph = _graph(ctx)
    _code_evidence(ctx, graph)
    (rev,) = ctx.db.execute(
        "SELECT layout_revision FROM core.canvas_layout_versions WHERE pool_id=%s", (ctx.pool_id,)
    ).fetchone()
    positions = dict(
        ctx.db.execute(
            "SELECT node_id,position FROM core.node_layouts WHERE pool_id=%s", (ctx.pool_id,)
        ).fetchall()
    )
    board = {}
    nodes = []
    for node in graph.nodes.values():
        if node.node_type != "USERFLOW":
            continue
        detail = _drilldown(graph, node.node_id)
        owners = {}
        for task in detail.tasks:
            if task.task_node_id not in board:
                board[task.task_node_id] = _board_item(ctx, task)
            owners.update((a.user_id, a) for a in task.assignees)
        nodes.append(
            s.CanvasNodeView(
                node_id=node.node_id,
                revision=node.revision,
                title=node.title,
                position=positions.get(node.node_id, {"x": 0, "y": 0}),
                assignees=list(owners.values()),
                zoom_level_2=detail,
                tasks=[board[t.task_node_id] for t in detail.tasks],
            )
        )
    flows = {n.node_id for n in nodes}
    edges = [
        e
        for e in graph.edges
        if e.relation_type == "FLOWS_TO" and e.source_node_id in flows and e.target_node_id in flows
    ]
    return s.UserFlowCanvasView(pool_id=ctx.pool_id, layout_revision=rev, nodes=nodes, edges=edges)


def authorize_layout_nodes(ctx, node_ids):
    ids = list(node_ids)
    found = ctx.db.execute(
        """
        SELECT node_id FROM core.node_visibility WHERE pool_id=%s AND node_id=ANY(%s)
          AND node_type='USERFLOW' AND NOT archived AND min_role=ANY(%s)
    """,
        (ctx.pool_id, ids, knowledge._roles(ctx)),
    ).fetchall()
    if len(found) != len(set(ids)):
        raise missing()


def update_layout(ctx, payload):
    authorize_layout_nodes(ctx, payload.positions)
    if any(not math.isfinite(v) for pos in payload.positions.values() for v in (pos.x, pos.y)):
        raise DomainError(422, s.ErrorCode.VALIDATION_ERROR, "Coordinates must be finite")
    result = ctx.db.execute(
        """
        UPDATE core.canvas_layout_versions SET layout_revision=layout_revision+1
        WHERE pool_id=%s AND layout_revision=%s
    """,
        (ctx.pool_id, payload.expected_layout_revision),
    )
    if not result.rowcount:
        raise knowledge.conflict("The canvas layout changed")
    with ctx.db.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO core.node_layouts(pool_id,node_id,position) VALUES (%s,%s,%s)
            ON CONFLICT (pool_id,node_id) DO UPDATE SET position=excluded.position
        """,
            [(ctx.pool_id, name, Jsonb(pos.model_dump())) for name, pos in payload.positions.items()],
        )
    for node_id in payload.positions:
        knowledge._event(ctx, node_id)
    return canvas(ctx)


def replay_layout(ctx, payload):
    authorize_layout_nodes(ctx, payload.positions)
    return canvas(ctx)


def _attach_snapshot(graph, task_id, snapshot, findings):
    """Report syntax observed in sanitized source, scoped to one commit."""

    def code_node(path, label, category, line=None):
        name = "ast-" + s.canonical_hash(
            [snapshot.repository_id, snapshot.head_commit_sha, path, category, label, line]
        )
        if name in graph.nodes and name not in graph.locations:
            return None
        graph.nodes[name] = s.GraphNodeView(node_id=name, node_type="CODE_ENTITY", title=label, revision=1)
        graph.locations[name] = path if line is None else f"{path}:{line}"
        return name

    def connect(source, target, relation, provenance="EXTRACTED", confidence=1):
        graph.edges.append(
            s.GraphEdgeView(
                source_node_id=source,
                target_node_id=target,
                relation_type=relation,
                provenance=provenance,
                confidence=confidence,
            )
        )

    files = {}
    for file in snapshot.modified_files:
        content = file.content_at_commit
        if (
            file.change_type == "DELETED"
            or not file.file_path.endswith(".py")
            or not content
            or len(content) > 512_000
        ):
            continue
        try:
            tree = ast.parse(content)
        except (SyntaxError, ValueError, RecursionError, UnicodeError):
            continue
        path = file.file_path
        file_id = code_node(path, path, "FILE")
        if not file_id:
            continue
        connect(task_id, file_id, "OBSERVED_FILE")
        spans = []
        files[path] = (file_id, len(content.splitlines()), spans)
        pending = [(tree, file_id, "")]
        while pending:
            parent, parent_id, scope = pending.pop()
            for child in ast.iter_child_nodes(parent):
                if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    qualname = f"{scope}.{child.name}" if scope else child.name
                    symbol = code_node(path, qualname, type(child).__name__, child.lineno)
                    if symbol:
                        connect(parent_id, symbol, "DEFINES_STRUCT")
                        spans.append((child.lineno, child.end_lineno, symbol))
                        pending.append((child, symbol, qualname))
                else:
                    pending.append((child, parent_id, scope))
    if not files:
        return False
    graph.coverage = "CHANGED_FILES"
    graph.commit = snapshot.head_commit_sha
    graph.extractor = f"python-ast/{sys.version_info.major}.{sys.version_info.minor}"
    links = {}
    for finding in findings:
        target = graph.nodes.get(finding.node_id)
        if not target or target.revision != finding.revision or finding.category == "INSUFFICIENT_EVIDENCE":
            continue
        for location in finding.evidence_locations:
            match = re.fullmatch(r"(.+?):([1-9]\d*)(?:-([1-9]\d*))?", location)
            path = location if location in files else match[1] if match else None
            if path not in files:
                continue
            file_id, line_count, spans = files[path]
            source = file_id
            if path != location:
                if len(match[2]) > 9 or len(match[3] or "") > 9:
                    continue
                start, end = int(match[2]), int(match[3] or match[2])
                if not 1 <= start <= end <= line_count:
                    continue
                containing = [(hi - lo, symbol) for lo, hi, symbol in spans if lo <= start and end <= hi]
                if containing:
                    source = min(containing)[1]
            pair = (source, target.node_id)
            links[pair] = max(links.get(pair, 0), finding.confidence)
    for (source, target_id), confidence in links.items():
        connect(source, target_id, "DRIFT_EVIDENCE", "INFERRED", confidence)
    return True


def _code_evidence(ctx, graph):
    # The graph envelope has one commit and extractor stamp. Select the most
    # recent authorized snapshot with parseable files, never mix commit scopes.
    from crewloom_core.db.analysis import graph_evidence

    for task_id, snapshot, findings in graph_evidence(ctx):
        if task_id in graph.tasks and _attach_snapshot(graph, task_id, snapshot, findings):
            break


def _impact_item(node, kind, reason, confidence=1, *, task_ids=(), checks=()):
    return s.ImpactItem(
        **node.model_dump(),
        impact=kind,
        confidence=confidence,
        reason=reason,
        task_node_ids=list(task_ids),
        required_check_ids=list(checks),
    )


def _impacts(graph, source):
    """Start at the changed fact. Binding follows only reverse pack-dependency edges."""
    links = defaultdict(list)
    for e in graph.edges:
        links[e.target_node_id].append(
            (e.source_node_id, e, e.relation_type in {"REQUIRES", "REQUIRES_CONTRACT"})
        )
        if e.relation_type in {"SPLITS_INTO", "GOVERNS", "FLOWS_TO", "OBSERVED_FILE", "DEFINES_STRUCT"}:
            links[e.source_node_id].append((e.target_node_id, e, False))
    # Higher rank is a stronger reason: binding (2), reference (1), inferred (0).
    best = {source: (2, 1.0, "")}
    queue = deque([source])
    direct = {target for target, _, _ in links[source]}
    while queue:
        current = queue.popleft()
        rank, confidence, _ = best[current]
        for target, edge, binding in links[current]:
            if target == source:
                continue
            if graph.nodes[current].node_type == "TASK" and edge.relation_type != "OBSERVED_FILE":
                continue
            edge_rank = 0 if edge.provenance == "INFERRED" else 2 if binding else 1
            score = min(rank, edge_rank), min(confidence, edge.confidence)
            if target not in best or score > best[target][:2]:
                best[target] = (*score, edge.relation_type)
                queue.append(target)
    del best[source]
    return direct, best


def domino(ctx, node_id):
    graph = _graph(ctx)
    _code_evidence(ctx, graph)
    if node_id not in graph.nodes:
        raise missing()
    source = graph.nodes[node_id]
    category = "module_contract_change" if source.node_type == "CONTRACT" else "impact_analysis_display"
    revision, mode = tasks._policy(ctx, category)
    policy = s.PolicyResolution(
        category=category,
        effective_mode=mode,
        policy_revision=revision,
        action={"AUTO": "APPLY", "APPROVAL_REQUIRED": "QUEUE_APPROVAL", "NOTIFY_ONLY": "NOTIFY"}[mode],
    )
    columns = [
        s.ImpactColumn(stage=i, title=title, items=[])
        for i, title in enumerate(
            ("Changed specification", "Direct impact", "Affected work and code", "Next actions")
        )
    ]
    columns[0].items.append(_impact_item(source, "BINDING_CHANGE", "Selected revision"))
    direct, affected = _impacts(graph, node_id)
    for target, (rank, confidence, relation) in sorted(affected.items()):
        node = graph.nodes[target]
        kind = ("INFERRED", "REFERENCE_ONLY", "BINDING_CHANGE")[rank]
        if node.node_type not in {"TASK", "CODE_ENTITY"}:
            if target in direct:
                columns[1].items.append(_impact_item(node, kind, relation, confidence))
            continue
        task_ids = [target] if node.node_type == "TASK" else []
        item = _impact_item(node, kind, relation, confidence, task_ids=task_ids)
        columns[2].items.append(item)
        if not task_ids:
            continue
        if kind != "BINDING_CHANGE":
            columns[3].items.append(item.model_copy(update={"reason": "Review the reference"}))
            continue
        columns[3].items.append(item.model_copy(update={"reason": "Refresh the context pack"}))
        plan = _current_plan(ctx, target)
        checks = (
            [check.check_id for check in plan.definition.checks] if plan and plan.state == "APPROVED" else []
        )
        columns[3].items.append(
            item.model_copy(
                update={
                    "reason": "Re-run candidate verification" if checks else "Review the verification plan",
                    "required_check_ids": checks,
                }
            )
        )
    return s.DominoImpactView(source_node_id=node_id, columns=columns, policy=policy)
