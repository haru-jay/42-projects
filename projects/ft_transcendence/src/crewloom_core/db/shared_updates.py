"""Deliver versioned organization-source updates under the original importer's delegation."""

from dataclasses import replace

from psycopg.rows import dict_row
from starlette.requests import Request

from crewloom_core.api.access import DomainError, PoolAccess, database, forbidden, missing
from crewloom_core.config import Settings
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import knowledge


def capture_grant(ctx, proposal_id, source_pool):
    inserted = ctx.db.execute(
        """
        INSERT INTO core.shared_import_grants(proposal_id,source_membership_revision,destination_membership_revision)
        SELECT %s,src.membership_revision,dest.membership_revision
        FROM core.actor_snapshots src JOIN core.actor_snapshots dest USING(user_id)
        WHERE src.pool_id=%s AND dest.pool_id=%s AND src.user_id=%s AND src.is_active AND dest.is_active
    """,
        (proposal_id, source_pool, ctx.pool_id, ctx.actor),
    )
    if not inserted.rowcount:
        raise forbidden()


def follow_approved_import(ctx, proposal_id):
    # A new explicit import by the original importer can renew a stale grant.
    # Derived changes and decisions by a different reviewer never renew delegation.
    subscription = ctx.db.execute(
        """
        INSERT INTO core.shared_update_subscriptions AS sub
            (destination_pool_id,destination_node_id,source_pool_id,source_node_id,grant_id)
        SELECT p.pool_id,p.target_node_id,l.source_pool_id,l.source_node_id,g.proposal_id
        FROM core.shared_import_grants g JOIN core.change_proposals p USING(proposal_id)
        JOIN core.proposal_shared_sources l USING(proposal_id) WHERE g.proposal_id=%s
        ON CONFLICT (destination_pool_id,destination_node_id) DO UPDATE SET grant_id=excluded.grant_id
        WHERE (sub.source_pool_id,sub.source_node_id)=(excluded.source_pool_id,excluded.source_node_id)
          AND (SELECT proposer_principal FROM core.change_proposals WHERE proposal_id=sub.grant_id)=
              (SELECT proposer_principal FROM core.change_proposals WHERE proposal_id=excluded.grant_id)
        RETURNING grant_id
    """,
        (proposal_id,),
    ).fetchone()
    if subscription:
        # The source may already have advanced while the initial import awaited approval.
        ctx.db.execute(
            """
            INSERT INTO core.shared_update_deliveries(grant_id,source_revision)
            SELECT l.proposal_id,n.current_revision FROM core.proposal_shared_sources l
            JOIN core.knowledge_nodes n ON (n.pool_id,n.node_id)=(l.source_pool_id,l.source_node_id)
            WHERE l.proposal_id=%s AND n.current_revision>l.source_revision ON CONFLICT DO NOTHING
        """,
            (proposal_id,),
        )


def _context(db, settings, item, pools):
    if len(pools) != 2 or len({row[1] for row in pools}) != 1 or any(row[2] != "ACTIVE" for row in pools):
        raise missing()
    revisions = {row[0]: row[3] for row in pools}
    request = Request({"type": "http", "method": "POST", "path": "/", "headers": []})
    ctx = PoolAccess(
        db,
        request,
        item["destination_pool"],
        item["actor"],
        "GUEST",
        "shared-update-worker",
        revisions[item["destination_pool"]],
        settings,
    )
    destination = ctx.as_user(
        item["actor"], "DEVELOPER", expected_revision=item["destination_membership_revision"]
    )
    source = replace(ctx, pool_id=item["source_pool"], pool_revision=revisions[item["source_pool"]]).as_user(
        item["actor"], expected_revision=item["source_membership_revision"]
    )
    return replace(destination, other_role=source.role)


def _deliver(ctx, item):
    source_pool, source_node = item["source_pool"], item["source_node"]
    target, revision = item["target"], item["source_revision"]
    current = ctx.db.execute(
        """
        SELECT n.current_revision FROM core.shared_update_subscriptions sub JOIN core.node_visibility n
          ON (n.pool_id,n.node_id)=(sub.source_pool_id,sub.source_node_id)
        WHERE sub.grant_id=%s AND NOT n.archived AND n.min_role IS NOT NULL
    """,
        (item["grant_id"],),
    ).fetchone()
    if current != (revision,):
        return None
    duplicate = ctx.db.execute(
        """
        SELECT 1 FROM core.proposal_shared_sources l JOIN core.change_proposals p USING(proposal_id)
        WHERE (p.pool_id,p.target_node_id,l.source_pool_id,l.source_node_id,l.source_revision)=(%s,%s,%s,%s,%s)
        LIMIT 1
    """,
        (ctx.pool_id, target, source_pool, source_node, revision),
    ).fetchone()
    if duplicate:
        return None
    cyclic = ctx.db.execute(
        """
        WITH RECURSIVE lineage(pool_id,node_id,revision) AS (
            VALUES (%s::uuid,%s::text,%s::int)
            UNION
            SELECT l.source_pool_id,l.source_node_id::text,l.source_revision FROM lineage a
            JOIN core.org_shared_links l ON (l.destination_pool_id,l.destination_node_id,l.destination_revision)
                                          =(a.pool_id,a.node_id,a.revision)
        ) SELECT 1 FROM lineage WHERE pool_id=%s AND node_id=%s LIMIT 1
    """,
        (source_pool, source_node, revision, ctx.pool_id, target),
    ).fetchone()
    if cyclic:
        return None
    return knowledge._shared_import(
        ctx,
        s.ImportRequest(
            source_kind="ORG_SHARED",
            source_reference=f"{source_pool}/{source_node}",
            source_revision=str(revision),
            requested_node_prefix=target.removesuffix(source_node),
        ),
        automatic=True,
    )


def run_once(settings=None, *, pool_id=None):
    """Process one destination delivery. Proposal, cursor and notifications commit atomically."""
    settings = settings or Settings()
    with database(settings) as db, db.cursor(row_factory=dict_row) as cursor:
        item = cursor.execute(
            """
            SELECT d.delivery_id,d.grant_id,d.source_revision,l.source_node_id AS source_node,
                   l.source_pool_id AS source_pool,p.pool_id AS destination_pool,p.target_node_id AS target,
                   p.proposer_principal AS actor,g.source_membership_revision,g.destination_membership_revision
            FROM core.shared_update_deliveries d JOIN core.shared_import_grants g ON g.proposal_id=d.grant_id
            JOIN core.change_proposals p ON p.proposal_id=g.proposal_id
            JOIN core.proposal_shared_sources l ON l.proposal_id=g.proposal_id
            WHERE d.state='PENDING' AND d.available_at<=clock_timestamp() AND (%s::uuid IS NULL OR p.pool_id=%s)
            ORDER BY d.available_at,d.delivery_id LIMIT 1
        """,
            (pool_id, pool_id),
        ).fetchone()
        if not item:
            return False
        # API imports and the worker use the same ordering. Lock the envelope last, so
        # a concurrent explicit import can register a catch-up delivery without deadlocking.
        pools = db.execute(
            """
            SELECT pool_id,org_id,lifecycle,pool_revision FROM core.knowledge_pools
            WHERE pool_id=ANY(%s) ORDER BY pool_id FOR UPDATE
        """,
            ([item["source_pool"], item["destination_pool"]],),
        ).fetchall()
        locked = db.execute(
            """
            SELECT attempts FROM core.shared_update_deliveries WHERE delivery_id=%s AND state='PENDING'
              AND available_at<=clock_timestamp() FOR UPDATE
        """,
            (item["delivery_id"],),
        ).fetchone()
        if not locked:
            return False
        proposal, error = None, None
        try:
            with db.transaction():
                ctx = _context(db, settings, item, pools)
                proposal = _deliver(ctx, item)
                if proposal:
                    db.execute(
                        "UPDATE core.knowledge_pools SET pool_revision=pool_revision+1 WHERE pool_id=%s",
                        (ctx.pool_id,),
                    )
        except DomainError as exc:
            error = exc.code.value
            if exc.retryable or exc.code == s.ErrorCode.REAPPROVAL_REQUIRED:
                # A required referenced copy can arrive independently of this delivery.
                delay = min(3600, 2 ** min(locked[0] + 1, 12))
                db.execute(
                    """
                    UPDATE core.shared_update_deliveries SET attempts=attempts+1,last_error=%s,
                        available_at=clock_timestamp()+make_interval(secs=>%s) WHERE delivery_id=%s
                """,
                    (error, delay, item["delivery_id"]),
                )
                return True
        db.execute(
            """
            UPDATE core.shared_update_deliveries SET attempts=attempts+1,state=%s,last_error=%s,proposal_id=%s
            WHERE delivery_id=%s
        """,
            ("DELIVERED" if proposal else "SKIPPED", error, proposal, item["delivery_id"]),
        )
        return True
