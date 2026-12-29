"""Writes observations. Running the same data through twice changes nothing.

How a revised value is handled: suppose we stored 100 for 1 March, available 8 March,
and on 20 April the source shows 105 instead. Overwriting would let a backtest standing
at 10 March see a number nobody had yet. So 100 stays, and 105 is added as a second
version, available 20 April. If the source changes again on the same day, that day's
version is updated, because dates are the finest step we track.

Limit: a revision made before our first fetch is invisible. The first value we see is
taken as the original.
"""

from collections.abc import Iterable

import psycopg

from pipeline.connectors import Observation


def save(conn: psycopg.Connection, source: str, observations: Iterable[Observation]) -> int:
    """Store the observations in one transaction. Returns how many rows were added or changed."""
    with conn.transaction():
        # COPY into a scratch table, then merge with set-based SQL: far faster than row-by-row
        # inserts, and it streams, so memory stays flat however much the connector yields.
        conn.execute("DROP TABLE IF EXISTS pg_temp.incoming")
        conn.execute(
            "CREATE TEMP TABLE incoming (metric text, entity text, observed_date date,"
            " available_date date, value double precision) ON COMMIT DROP"
        )
        with conn.cursor() as cur, cur.copy("COPY pg_temp.incoming FROM STDIN") as copy:
            for observation in observations:
                copy.write_row(observation)
        conn.execute("ANALYZE pg_temp.incoming")

        clash = conn.execute(
            "SELECT metric, entity, observed_date, available_date FROM pg_temp.incoming"
            " GROUP BY 1, 2, 3, 4 HAVING min(value) <> max(value) LIMIT 1"
        ).fetchone()
        if clash:
            raise ValueError(f"{source} returned different values for the same key: {clash}")

        # Sorted inserts mean two workers writing the same rows lock them in the same order.
        conn.execute(
            "INSERT INTO series (source, metric, entity)"
            " SELECT DISTINCT %s, metric, entity FROM pg_temp.incoming ORDER BY 2, 3"
            " ON CONFLICT DO NOTHING",
            [source],
        )
        added = conn.execute(
            """
            INSERT INTO observations (series_id, observed_date, available_date, value)
            SELECT DISTINCT s.id, i.observed_date, i.available_date, i.value
            FROM pg_temp.incoming i
            JOIN series s ON (s.source, s.metric, s.entity) = (%s, i.metric, i.entity)
            ORDER BY 1, 2, 3
            ON CONFLICT DO NOTHING
            """,
            [source],
        ).rowcount
        # Silent revisions: the source's newest version differs from our newest version.
        revised = conn.execute(
            """
            WITH theirs AS (
                SELECT DISTINCT ON (s.id, i.observed_date) s.id AS series_id, i.observed_date, i.value
                FROM pg_temp.incoming i
                JOIN series s ON (s.source, s.metric, s.entity) = (%s, i.metric, i.entity)
                ORDER BY s.id, i.observed_date, i.available_date DESC
            )
            INSERT INTO observations (series_id, observed_date, available_date, value)
            SELECT theirs.series_id, theirs.observed_date,
                   greatest((clock_timestamp() AT TIME ZONE 'UTC')::date, ours.available_date), theirs.value
            -- One index lookup per row. A plain join can turn quadratic when Postgres has
            -- no statistics yet for a newly added source.
            FROM theirs CROSS JOIN LATERAL (
                SELECT o.available_date, o.value FROM observations o
                WHERE o.series_id = theirs.series_id AND o.observed_date = theirs.observed_date
                ORDER BY o.available_date DESC LIMIT 1
            ) ours
            WHERE theirs.value <> ours.value
            ORDER BY 1, 2
            ON CONFLICT (series_id, observed_date, available_date)
            DO UPDATE SET value = excluded.value, ingested_at = now()
            """,
            [source],
        ).rowcount
    return added + revised
