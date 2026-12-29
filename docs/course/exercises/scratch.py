"""An empty practice database for the exercises, on the same server as your real one.

    from scratch import fresh           # in an exercise: conn = fresh()
    uv run python docs/course/exercises/scratch.py    # removes the practice database

Every exercise starts from an empty one, so you can change a script and run it again. The real
database is used only to give the CREATE and DROP commands.
"""

import os

import psycopg
from psycopg import sql

from pipeline.db import connect, migrate

NAME = os.environ.get("COURSE_DATABASE", "course")
REAL = os.environ["PGDATABASE"]  # from .env


def fresh() -> psycopg.Connection:
    """Create the practice database again, with this project's empty tables, and connect to it."""
    drop()
    with connect() as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(NAME)))
    os.environ["PGDATABASE"] = NAME  # from here on, connect() goes there
    conn = connect()
    migrate(conn)
    return conn


def drop() -> None:
    assert NAME.endswith("course") and NAME != REAL, "refusing to drop a database that is not for practice"
    os.environ["PGDATABASE"] = REAL
    with connect() as conn:
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(NAME)))


if __name__ == "__main__":
    drop()
    print("removed the practice database")
