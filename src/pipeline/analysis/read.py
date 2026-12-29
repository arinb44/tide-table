"""Reads the database into data frames. All the SQL of the analysis is here.

Dates travel as day numbers since 1970, because turning a hundred thousand Python dates into
pandas dates takes longer than the query itself.
"""

import pandas as pd
import psycopg


def versions(conn: psycopg.Connection, source: str, metric: str, entities: list[str]) -> pd.DataFrame:
    """Every published version of every value. The signals work out what was known when."""
    return _dated(conn, """
        SELECT s.entity, o.observed_date - DATE '1970-01-01' AS observed_date,
               o.available_date - DATE '1970-01-01' AS available_date, o.value
        FROM series s JOIN observations o ON o.series_id = s.id
        WHERE s.source = %s AND s.metric = %s AND s.entity = ANY(%s)
        ORDER BY s.entity, o.observed_date, o.available_date""", [source, metric, entities])


def latest(conn: psycopg.Connection, source: str, metric: str, entities: list[str]) -> pd.DataFrame:
    """The newest version of every value: right for a chart, look-ahead in a test."""
    return _dated(conn, """
        SELECT entity, observed_date - DATE '1970-01-01' AS observed_date,
               available_date - DATE '1970-01-01' AS available_date, value
        FROM observations_as_of(%s, %s) WHERE entity = ANY(%s)
        ORDER BY entity, observed_date""", [source, metric, entities])


def daily(conn: psycopg.Connection, source: str, metric: str, entities: list[str]) -> pd.DataFrame:
    """The newest versions as a table: one row per date, one column per entity."""
    return latest(conn, source, metric, entities).pivot(index="observed_date", columns="entity", values="value")


def every(conn: psycopg.Connection, source: str, metric: str) -> pd.DataFrame:
    """The newest version of every value of all entities that have this metric."""
    return _dated(conn, """
        SELECT entity, observed_date - DATE '1970-01-01' AS observed_date,
               available_date - DATE '1970-01-01' AS available_date, value
        FROM observations_as_of(%s, %s) ORDER BY entity, observed_date""", [source, metric])


def recent(conn: psycopg.Connection, source: str, metrics: list[str], days: int) -> pd.DataFrame:
    """The newest version of the values of each series' last `days` days, for many metrics at once."""
    return _dated(conn, """
        SELECT s.entity, s.metric, o.observed_date - DATE '1970-01-01' AS observed_date,
               o.available_date - DATE '1970-01-01' AS available_date, o.value
        FROM series s
        CROSS JOIN LATERAL (SELECT max(observed_date) AS day FROM observations WHERE series_id = s.id) newest
        CROSS JOIN LATERAL (
            SELECT DISTINCT ON (observed_date) observed_date, available_date, value FROM observations
            WHERE series_id = s.id AND observed_date > newest.day - %s
            ORDER BY observed_date, available_date DESC
        ) o
        WHERE s.source = %s AND s.metric = ANY(%s)""", [days, source, metrics])


def freshness(conn: psycopg.Connection) -> pd.DataFrame:
    """The latest day of each source's entities, and when that day's value became public."""
    return _dated(conn, """
        SELECT s.source, s.entity, max(o.observed_date) - DATE '1970-01-01' AS observed_date,
               max(o.available_date) - DATE '1970-01-01' AS available_date
        FROM series s CROSS JOIN LATERAL (
            SELECT observed_date, available_date FROM observations
            WHERE series_id = s.id ORDER BY observed_date DESC, available_date DESC LIMIT 1
        ) o
        GROUP BY s.source, s.entity ORDER BY s.source, s.entity""")


def jobs(conn: psycopg.Connection) -> pd.DataFrame:
    """The latest job of each part of each source, and when that part last succeeded."""
    return _frame(conn, """
        SELECT DISTINCT ON (source, part) source, part, status, attempts, created_at, last_error,
               max(finished_at) FILTER (WHERE status = 'succeeded') OVER (PARTITION BY source, part) AS last_success
        FROM jobs ORDER BY source, part, id DESC""")


def disruptions(conn: psycopg.Connection) -> pd.DataFrame:
    """Named events. Context for a reader only: see connectors/_disruptions.py."""
    return _frame(conn, "SELECT name, kind, start_date, end_date, places, first_seen FROM disruptions ORDER BY start_date DESC")


def _dated(conn: psycopg.Connection, query: str, params: list | None = None) -> pd.DataFrame:
    frame = _frame(conn, query, params)
    for column in ("observed_date", "available_date"):
        frame[column] = pd.to_datetime(frame[column].astype("int64"), unit="D").astype("datetime64[s]")
    return frame


def _frame(conn: psycopg.Connection, query: str, params: list | None = None) -> pd.DataFrame:
    cur = conn.execute(query, params)
    return pd.DataFrame(cur.fetchall(), columns=[column.name for column in cur.description])
