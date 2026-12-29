"""Lesson 5. The same question asked two ways, for a source that Postgres has no statistics about."""

import time
from datetime import date, timedelta

from pipeline import store
from pipeline.connectors import Observation

from scratch import fresh

THEIRS = """
    WITH theirs AS (
        SELECT DISTINCT ON (s.id, i.observed_date) s.id AS series_id, i.observed_date, i.value
        FROM incoming i JOIN series s ON (s.source, s.metric, s.entity) = (%(source)s, i.metric, i.entity)
        ORDER BY s.id, i.observed_date, i.available_date DESC
    )"""
# The first version of store.save: join everything, and let Postgres choose how.
PLAIN_JOIN = THEIRS + """, ours AS (
        SELECT DISTINCT ON (series_id, observed_date) series_id, observed_date, o.value
        FROM observations o JOIN theirs USING (series_id, observed_date)
        ORDER BY series_id, observed_date, o.available_date DESC
    )
    SELECT count(*) FROM theirs JOIN ours USING (series_id, observed_date) WHERE theirs.value <> ours.value"""
# Today's version: one index lookup per incoming row, whatever Postgres believes.
LOOKUPS = THEIRS + """
    SELECT count(*) FROM theirs CROSS JOIN LATERAL (
        SELECT o.value FROM observations o
        WHERE o.series_id = theirs.series_id AND o.observed_date = theirs.observed_date
        ORDER BY o.available_date DESC LIMIT 1
    ) ours WHERE theirs.value <> ours.value"""


def rows(metric: str, entities: int) -> list[Observation]:
    days = [date(2015, 1, 1) + timedelta(days=n) for n in range(1000)]
    return [Observation(metric, f"E{entity}", day, day, 1.0) for entity in range(entities) for day in days]


with fresh() as conn:
    # Postgres refreshes statistics by itself about once a minute. Off here, so the result is always the same.
    conn.execute("ALTER TABLE observations SET (autovacuum_enabled = false)")
    conn.execute("ALTER TABLE series SET (autovacuum_enabled = false)")

    def seconds(query: str, source: str) -> str:
        begun = time.perf_counter()
        conn.execute(query, {"source": source})
        return f"{time.perf_counter() - begun:.3f} s"

    store.save(conn, "first", rows("transits", 100))
    conn.execute("ANALYZE observations, series")  # the statistics now know the source "first", and no other
    for entities in (1, 2, 4):
        source = f"new{entities}"
        store.save(conn, source, rows(f"views{entities}", entities))
        conn.execute("DROP TABLE IF EXISTS incoming")
        conn.execute("CREATE TEMP TABLE incoming AS SELECT * FROM observation_versions WHERE source = %s", [source])
        conn.execute("ANALYZE incoming")
        print(f"{entities * 1000} rows: plain join {seconds(PLAIN_JOIN, source)}, lookups {seconds(LOOKUPS, source)}")
    conn.execute("ANALYZE observations, series")
    print(f"4000 rows, new statistics: plain join {seconds(PLAIN_JOIN, source)}")
