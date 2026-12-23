"""Run the Phase C database-backed job consumer."""

import argparse
from collections import deque
import signal
import time

import psycopg

from crewloom_core.config import Settings
from crewloom_core.db import operations
from crewloom_core.db.shared_updates import run_once as deliver_shared_update
from crewloom_core.worker.evidence import run_once as scan_evidence
from crewloom_core.worker.jobs import run_once


def register(db, name):
    locked, = db.execute("SELECT pg_try_advisory_lock(hashtextextended('crewloom.worker.' || %s, 0))",
                         (name,)).fetchone()
    if not locked:
        raise RuntimeError("Worker identity is already running")
    db.execute("""
        INSERT INTO core.analysis_worker_instances AS w
            (instance_id,backend_pid,backend_start,last_poll,acknowledged_backup)
        SELECT %s,pid,backend_start,'-infinity'::timestamptz,NULL FROM pg_stat_activity WHERE pid=pg_backend_pid()
        ON CONFLICT(instance_id) DO UPDATE SET backend_pid=excluded.backend_pid, backend_start=excluded.backend_start,
            last_poll=excluded.last_poll, acknowledged_backup=NULL
    """, (name,))


def consume(db, settings, *, once):
    name = settings.worker_instance_id
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    if not once:
        if name not in settings.worker_instance_ids:
            raise RuntimeError("Worker identity is missing from CORE_WORKER_INSTANCE_IDS")
        register(db, name)
    session = db.execute("SELECT pid,backend_start FROM pg_stat_activity WHERE pid=pg_backend_pid()").fetchone()
    consumers = deque((deliver_shared_update, run_once, scan_evidence))
    while not stopping:
        with db.transaction():
            db.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
            backup = operations.admit(db, operations.WORKER)
            processed = False
            if backup is None:
                token = operations.worker_session.set(session)
                try:
                    processed = any(consume_one(settings) for consume_one in consumers)
                finally:
                    operations.worker_session.reset(token)
                consumers.rotate(-1)
            if once:
                return 1 if backup else 0
            db.execute("""UPDATE core.analysis_worker_instances SET last_poll=clock_timestamp(),
                          acknowledged_backup=%s WHERE instance_id=%s""", (backup, name))
        if not processed and not stopping:
            time.sleep(1)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--once", action="store_true", help="process at most one available job and exit")
    modes.add_argument("--health", action="store_true", help="check this worker's database session and last poll")
    args = parser.parse_args()
    settings = Settings()
    if not settings.database_url:
        parser.exit(1, "Worker database unavailable\n")
    try:
        with psycopg.connect(settings.database_url.get_secret_value(), connect_timeout=5, autocommit=True) as db:
            operations.require_schema(db)
            if args.health:
                ready = any(name == settings.worker_instance_id and live
                            for name, _, live in operations.live_instances(db))
                print("READY" if ready else "UNAVAILABLE")
                return 0 if ready else 1
            return consume(db, settings, once=args.once)
    except (psycopg.Error, operations.SchemaUnavailable):
        parser.exit(1, "Worker database or schema unavailable\n")


if __name__ == "__main__":
    raise SystemExit(main())
