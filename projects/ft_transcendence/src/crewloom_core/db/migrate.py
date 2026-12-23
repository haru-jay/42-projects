"""Apply the core schema migration as its owner, after external DB bootstrap."""

from importlib.resources import files
from functools import cache

import psycopg

from crewloom_core.config import Settings


@cache
def migration_scripts():
    directory = files("crewloom_core.db").joinpath("migrations")
    scripts = sorted(directory.iterdir(), key=lambda path: path.name)
    migrations = [(int(s.name.split("_", 1)[0]), s) for s in scripts if s.name.endswith(".sql")]
    if [n for n, _ in migrations] != list(range(1, len(migrations) + 1)):
        raise RuntimeError("Non-contiguous migration files")
    return migrations


def migrate(database_url: str) -> None:
    with psycopg.connect(database_url, connect_timeout=5) as db:
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended('crewloom.core.migrate', 0))")
        db.execute("SET LOCAL search_path TO core, pg_catalog")
        db.execute("""
            CREATE TABLE IF NOT EXISTS core.schema_migrations (
                version integer PRIMARY KEY,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        versions = db.execute("SELECT version FROM core.schema_migrations ORDER BY version").fetchall()
        migrations = migration_scripts()
        if versions != [(n,) for n, _ in migrations[:len(versions)]]:
            raise RuntimeError("Unsupported core schema version")
        for version, script in migrations[len(versions):]:
            db.execute(script.read_text(encoding="utf-8"))
            db.execute("INSERT INTO core.schema_migrations (version) VALUES (%s)", (version,))
        db.execute(files("crewloom_core.db").joinpath("runtime_grants.sql").read_text(encoding="utf-8"))
        db.execute(files("crewloom_core.db").joinpath("operations_grants.sql").read_text(encoding="utf-8"))


if __name__ == "__main__":
    url = Settings().database_url
    if url is None:
        raise SystemExit("Set CORE_DATABASE_URL to the core database")
    migrate(url.get_secret_value())
