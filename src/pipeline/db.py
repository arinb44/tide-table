"""Database connection and migrations."""

import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv

ROOT = Path(__file__).parents[2]
load_dotenv(ROOT / ".env")  # variables that are already set win


def connect() -> psycopg.Connection:
    """Connect using the standard PG* variables. Autocommit: group writes with conn.transaction()."""
    if "PGDATABASE" not in os.environ:
        raise RuntimeError("No database configured. Run: cp .env.example .env")
    return psycopg.connect(autocommit=True, connect_timeout=10)


def migrate(conn: psycopg.Connection) -> list[str]:
    """Apply each migrations/*.sql file once, in name order. Returns the names applied now."""
    applied = []
    with conn.transaction():  # all or nothing
        # Two people migrating at once: the second waits here, then finds nothing to do.
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('pipeline migrate'))")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations"
            " (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        done = {name for (name,) in conn.execute("SELECT name FROM schema_migrations")}
        for path in sorted((ROOT / "migrations").glob("*.sql")):
            if path.name not in done:
                conn.execute(path.read_text())
                conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", [path.name])
                applied.append(path.name)
    return applied
