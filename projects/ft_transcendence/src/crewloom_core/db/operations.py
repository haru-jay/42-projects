"""Database admission and backup observations shared by all runtime processes."""

from contextvars import ContextVar

from crewloom_core.db.migrate import migration_scripts


# PostgreSQL's two-integer advisory-lock namespace, scoped to the current database.
LOCK_NAMESPACE = 277511
API = 1
WORKER = 2
BACKUP_CONTROL = 3
HEARTBEAT_SECONDS = 120
worker_session = ContextVar("worker_session", default=None)


class SchemaUnavailable(Exception):
    pass


def require_schema(db):
    versions = db.execute("SELECT version FROM core.schema_migrations ORDER BY version").fetchall()
    if versions != [(version,) for version, _ in migration_scripts()]:
        raise SchemaUnavailable()


def active_backup(db):
    row = db.execute("SELECT backup_id FROM core.backup_requests WHERE resumed_at IS NULL").fetchone()
    return row[0] if row else None


def admit(db, component):
    # The transaction holds the shared lock through its last domain write or model call.
    # Take it before observing the control row, so an already-admitted unit is visible to status.
    require_schema(db)
    already_active = active_backup(db)
    if already_active:
        return already_active
    db.execute("SELECT pg_advisory_xact_lock_shared(%s,%s)", (LOCK_NAMESPACE, component))
    return active_backup(db)


def protect_worker_transaction(db):
    # Job claim, external-call guards and publication use separate transactions.
    # If their enclosing loop session is lost, no later transaction may act on its admission.
    session = worker_session.get()
    if session is None:
        return
    db.execute("SELECT pg_advisory_xact_lock_shared(%s,%s)", (LOCK_NAMESPACE, WORKER))
    alive, = db.execute("""
        SELECT EXISTS(SELECT FROM pg_stat_activity s JOIN pg_locks l USING(pid)
          WHERE s.datname=current_database() AND s.pid=%s AND s.backend_start=%s
            AND l.locktype='advisory' AND l.granted AND l.mode='ShareLock'
            AND l.classid=%s AND l.objid=%s AND l.objsubid=2)
    """, (*session, LOCK_NAMESPACE, WORKER)).fetchone()
    if not alive:
        raise SchemaUnavailable()


def live_instances(db):
    return db.execute("""
        SELECT w.instance_id, CASE WHEN heartbeat.fresh THEN w.acknowledged_backup END,
               s.pid IS NOT NULL AND (heartbeat.fresh OR EXISTS (
                   SELECT FROM pg_locks l WHERE l.pid=s.pid AND l.locktype='advisory' AND l.granted
                   AND l.mode='ShareLock' AND l.classid=%s AND l.objid=%s AND l.objsubid=2))
        FROM core.analysis_worker_instances w LEFT JOIN pg_stat_activity s
          ON s.datname=current_database() AND s.pid=w.backend_pid AND s.backend_start=w.backend_start
        CROSS JOIN LATERAL (SELECT w.last_poll > clock_timestamp() - %s * interval '1 second' AS fresh) heartbeat
    """, (LOCK_NAMESPACE, WORKER, HEARTBEAT_SECONDS)).fetchall()


def backup_status(db, backup_id, expected):
    row = db.execute("SELECT resumed_at FROM core.backup_requests WHERE backup_id=%s", (backup_id,)).fetchone()
    if row is None:
        return None
    if row[0] is not None:
        return {"backup_id": str(backup_id), "state": "RESUMED"}
    holders = dict(db.execute("""
        SELECT objid::int, count(*) FROM pg_locks
        WHERE locktype='advisory' AND granted AND mode='ShareLock' AND objsubid=2
          AND classid=%s AND database=(SELECT oid FROM pg_database WHERE datname=current_database())
        GROUP BY objid
    """, (LOCK_NAMESPACE,)).fetchall())
    api_count, worker_count = holders.get(API, 0), holders.get(WORKER, 0)
    instances = live_instances(db)
    acknowledged = {name for name, ack, live in instances if live and ack == backup_id}
    worker_quiesced = worker_count == 0 and expected.issubset(acknowledged) and all(
        ack == backup_id for _, ack, live in instances if live
    )
    return {
        "backup_id": str(backup_id),
        "state": "QUIESCED" if api_count == 0 and worker_quiesced else "DRAINING",
        "api_quiesced": api_count == 0,
        "worker_quiesced": worker_quiesced,
        "active_api_transactions": api_count,
        "active_worker_transactions": worker_count,
    }
