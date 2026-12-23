"""Finish one attested pool deletion with the maintenance-only database login."""

import argparse
import os
from uuid import UUID

import psycopg

from crewloom_core.db import operations


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Process the next eligible unlocked pool")
    parser.add_argument("pool_id", type=UUID, nargs="?")
    parser.add_argument("deletion_id", type=UUID, nargs="?")
    args = parser.parse_args()
    if (args.once and (args.pool_id or args.deletion_id)) or (not args.once and not (args.pool_id and args.deletion_id)):
        parser.error("Use --once or supply both pool_id and deletion_id")
    url = os.environ.get("CORE_PURGER_DATABASE_URL")
    if not url:
        parser.error("Set CORE_PURGER_DATABASE_URL to the maintenance login")
    with psycopg.connect(url, connect_timeout=5) as db:
        operations.require_schema(db)
        if args.once:
            status, = db.execute("SELECT core.purge_next_pool()").fetchone()
        else:
            status, = db.execute("SELECT core.purge_pool(%s,%s)", (args.pool_id, args.deletion_id)).fetchone()
    print(status)
    return 0 if status in ("DELETED", "IDLE") else 1


if __name__ == "__main__":
    raise SystemExit(main())
