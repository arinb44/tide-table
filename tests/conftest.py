"""Tests use a real Postgres, in a database of their own named <PGDATABASE>_test.

It is dropped and rebuilt at the start of every run. Your data is never touched. If
Postgres is not running, every test errors: that is on purpose.
"""

import os

import pytest
from psycopg import sql

from pipeline import db


@pytest.fixture(scope="session", autouse=True)
def test_database():
    with db.connect() as conn:
        name = f"{conn.info.dbname}_test"
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    os.environ["PGDATABASE"] = name  # worker processes started by tests inherit it
    with db.connect() as conn:
        db.migrate(conn)


@pytest.fixture
def conn(test_database):
    """A connection to empty tables."""
    with db.connect() as conn:
        assert conn.info.dbname.endswith("_test")
        conn.execute("TRUNCATE jobs, observations, series RESTART IDENTITY")
        yield conn
