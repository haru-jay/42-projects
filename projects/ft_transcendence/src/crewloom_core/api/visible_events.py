"""A delegated, permission-filtered view of the committed domain outbox."""
from __future__ import annotations

import base64
import binascii
import json
import secrets
from typing import Annotated
from uuid import UUID, uuid5

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import APIRouter, Query, Request

from crewloom_core.api.access import DomainError, access, role_allows
from crewloom_core.api.model_output import ModelOutputRoute
from crewloom_core.contracts import shared_schemas as s
from crewloom_core.db import knowledge, merges, reviews, runs, tasks
from crewloom_core.worker import jobs


router = APIRouter(prefix="/internal/v1/pools/{pool_id}", route_class=ModelOutputRoute)


def _dispatch(ctx):
    # Writers in this pool serialize on its row. We number only committed rows,
    # under the counter lock shared by concurrent delivery/read transactions.
    last, = ctx.db.execute("""
        SELECT last_delivery_seq FROM core.event_delivery_counters WHERE pool_id=%s FOR UPDATE
    """, (ctx.pool_id,)).fetchone()
    assigned = ctx.db.execute("""
        WITH pending AS (
            SELECT event_id, row_number() OVER (ORDER BY pool_revision,created_at,event_id) AS ordinal
            FROM core.outbox_events WHERE pool_id=%s AND delivery_seq IS NULL
        )
        UPDATE core.outbox_events e SET delivery_seq=%s+pending.ordinal
        FROM pending WHERE e.event_id=pending.event_id
    """, (ctx.pool_id, last)).rowcount
    if assigned:
        last += assigned
        ctx.db.execute("UPDATE core.event_delivery_counters SET last_delivery_seq=%s WHERE pool_id=%s",
                       (last, ctx.pool_id))
    return last


def _cursor_scope(ctx):
    revision = int(ctx.request.headers["X-Actor-Membership-Revision"])
    return json.dumps(["visible-events-v1", str(ctx.pool_id), ctx.actor, ctx.role, revision],
                      ensure_ascii=False, separators=(",", ":")).encode()


def _decode(cursor, cipher, scope, latest):
    try:
        if len(cursor) != 48:
            raise ValueError
        token = base64.b64decode(cursor, altchars=b"-_", validate=True)
        value = cipher.decrypt(token[:12], token[12:], scope)
        position = int.from_bytes(value, "big")
        if len(value) != 8 or position > latest:
            raise ValueError
        return position
    except (ValueError, InvalidTag, UnicodeEncodeError, binascii.Error):
        raise DomainError(409, s.ErrorCode.CURSOR_EXPIRED, "Event cursor expired") from None


def _encode(position, cipher, scope):
    nonce = secrets.token_bytes(12)
    payload = cipher.encrypt(nonce, position.to_bytes(8, "big"), scope)
    return base64.urlsafe_b64encode(nonce + payload).decode()


def _refresh(identifier, topic):
    return s.VisibleEvent(notification_id=identifier, topic=topic, signal_kind="ACCESS_REFRESH_REQUIRED",
                          subject_id=None, invalidate_cursors=True)


def _task_subject(ctx, kind, data):
    task_id = data["task_node_id"]
    resource = data.get("resource_id")
    if resource:
        if ctx.db.execute("SELECT 1 FROM core.derived_jobs WHERE pool_id=%s AND job_id=%s AND kind='DRIFT'",
                          (ctx.pool_id, resource)).fetchone():
            jobs.authorize(ctx, resource)
            return resource
        planning = ctx.db.execute("""
            SELECT 1 FROM core.planning_changes WHERE pool_id=%s AND change_id=%s
        """, (ctx.pool_id, resource)).fetchone()
        if planning:
            knowledge.read_node(ctx, task_id)
            tasks.planning_change(ctx, resource)
        else:
            tasks.creation_proposal(ctx, resource)
        return resource
    knowledge.read_node(ctx, task_id)
    if kind == "REQUIREMENTS_CHANGED":
        tasks.requirements(ctx, task_id)
    else:
        tasks.read_task(ctx, task_id)
    return task_id


def _notification(ctx, row):
    seq, event_id, kind, data, previous_role, new_role = row
    identifier = uuid5(event_id, ctx.actor)
    if kind == "MEMBERSHIP_CHANGED":
        return _refresh(identifier, "MEMBERSHIP") if data["resource_id"] == ctx.actor else None
    if kind == "POLICY_CHANGED":
        return s.VisibleEvent(notification_id=identifier, topic="POLICY", subject_id=str(ctx.pool_id))
    if kind == "POOL_DELETION_CHANGED":
        if role_allows(ctx.role, "ADMIN"):
            return s.VisibleEvent(notification_id=identifier, topic="POOL", subject_id=data["resource_id"])
        return _refresh(identifier, "POOL")
    if kind == "NODE_CHANGED" and previous_role:
        before = role_allows(ctx.role, previous_role)
        after = bool(new_role and role_allows(ctx.role, new_role))
        if before != after:
            return _refresh(identifier, "KNOWLEDGE")
    try:
        if kind == "INDEX_CHANGED":
            jobs.authorize(ctx, data["job_id"])
            return s.VisibleEvent(notification_id=identifier, topic="KNOWLEDGE", subject_id=data["job_id"])
        if kind == "NODE_CHANGED":
            knowledge.read_node(ctx, data["node_id"])
            return s.VisibleEvent(notification_id=identifier, topic="KNOWLEDGE", subject_id=data["node_id"])
        if kind == "PROPOSAL_CHANGED":
            proposal = knowledge.read_proposal(ctx, data["proposal_id"])
            return s.VisibleEvent(notification_id=identifier, topic="KNOWLEDGE", subject_id=str(proposal.proposal_id))
        if kind in ("TASK_CHANGED", "REQUIREMENTS_CHANGED"):
            return s.VisibleEvent(notification_id=identifier, topic="TASKS", subject_id=_task_subject(ctx, kind, data))
        if kind == "VERIFICATION_CHANGED":
            run = runs.read_run(ctx, data["resource_id"])
            return s.VisibleEvent(notification_id=identifier, topic="TASKS", subject_id=run.request.task_node_id)
        if kind == "REVIEW_CHANGED":
            review = reviews.read_review(ctx, data["resource_id"])
            return s.VisibleEvent(notification_id=identifier, topic="REVIEWS", subject_id=str(review.review_id))
        if kind in ("MERGE_CHANGED", "RECOVERY_CHANGED"):
            op = merges.read_operation(ctx, data["operation_id"])
            return s.VisibleEvent(notification_id=identifier, topic="INTEGRATION", subject_id=str(op.operation_id))
    except DomainError as exc:
        if exc.status not in (403, 404):
            raise
    return None


def _page(ctx, query):
    latest = _dispatch(ctx)
    key, = ctx.db.execute("SELECT secret FROM core.visible_event_key WHERE singleton").fetchone()
    cipher, scope = AESGCM(bytes(key)), _cursor_scope(ctx)
    pos = latest if query.cursor is None else _decode(query.cursor, cipher, scope, latest)
    events = []
    refresh_topics = set()
    more = False
    # Keep scanning across private changes. A batch boundary cannot itself
    # reveal the presence of a hidden resource or set has_more.
    while pos < latest and not more:
        rows = ctx.db.execute("""
            SELECT delivery_seq,event_id,event_type,payload,previous_min_role,new_min_role
            FROM core.outbox_events WHERE pool_id=%s AND delivery_seq>%s AND delivery_seq<=%s
            ORDER BY delivery_seq LIMIT 256
        """, (ctx.pool_id, pos, latest)).fetchall()
        if not rows:
            raise DomainError(409, s.ErrorCode.CURSOR_EXPIRED, "Event cursor expired")
        for row in rows:
            if row[0] != pos + 1:
                raise DomainError(409, s.ErrorCode.CURSOR_EXPIRED, "Event cursor expired")
            event = _notification(ctx, row)
            if event and event.signal_kind == "ACCESS_REFRESH_REQUIRED" and event.topic in refresh_topics:
                event = None
            if event:
                if len(events) == query.limit:
                    more = True
                    break
                events.append(event)
                if event.signal_kind == "ACCESS_REFRESH_REQUIRED":
                    refresh_topics.add(event.topic)
            pos = row[0]
    return s.VisibleEventsPage(events=events, has_more=more, next_cursor=_encode(pos, cipher, scope))


@router.get("/events/visible", response_model=s.VisibleEventsPage)
def visible_events(pool_id: UUID, request: Request, query: Annotated[s.VisibleEventsQuery, Query()]):
    with access(request, pool_id, inactive_access="drain") as ctx:
        return _page(ctx, query)


@router.get("/events", response_model=s.EventsPage)
def service_events(
    pool_id: UUID, request: Request, after: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    with access(request, pool_id, capability="event-consumer", inactive_access="deletion") as ctx:
        latest = _dispatch(ctx)
        if after > latest:
            raise DomainError(409, s.ErrorCode.CURSOR_EXPIRED, "Event cursor is ahead of the stream")
        rows = ctx.db.execute("""
            SELECT event_id,delivery_seq,pool_revision,payload FROM core.outbox_events
            WHERE pool_id=%s AND delivery_seq>%s ORDER BY delivery_seq LIMIT %s
        """, (pool_id, after, limit)).fetchall()
        events = [
            s.OutboxEvent(event_id=eid, delivery_seq=seq, pool_revision=rev, data=data)
            for eid, seq, rev, data in rows
        ]
        cursor = events[-1].delivery_seq if events else after
        return s.EventsPage(events=events, next_cursor=cursor, has_more=cursor < latest)
