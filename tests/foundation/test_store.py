import time
from datetime import UTC, date, datetime, timedelta

import psycopg
import pytest

from pipeline import db, store
from pipeline.connectors import Observation

DAY, PUBLISHED = date(2024, 3, 1), date(2024, 3, 8)
DUPLICATES = """SELECT source, metric, entity, observed_date, available_date, count(*)
    FROM observation_versions GROUP BY 1, 2, 3, 4, 5 HAVING count(*) > 1"""


def today():
    return datetime.now(UTC).date()


def obs(value, available=PUBLISHED, entity="AAA"):
    return Observation("units", entity, DAY, available, value)


def versions(conn):
    return conn.execute(
        "SELECT available_date, value FROM observation_versions ORDER BY entity, available_date"
    ).fetchall()


def test_migrating_again_changes_nothing(conn):
    store.save(conn, "s", [obs(1)])
    assert db.migrate(conn) == []
    assert versions(conn) == [(PUBLISHED, 1)]


def test_saving_the_same_data_again_changes_nothing(conn):
    rows = [obs(1), obs(2, entity="BBB"), obs(1)]
    assert store.save(conn, "s", rows) == 2
    assert store.save(conn, "s", rows) == 0
    assert conn.execute(DUPLICATES).fetchall() == []


def test_silent_revision_keeps_the_old_value_and_dates_the_new_one_today(conn):
    store.save(conn, "s", [obs(100)])
    assert store.save(conn, "s", [obs(105)]) == 1
    assert store.save(conn, "s", [obs(105)]) == 0
    assert versions(conn) == [(PUBLISHED, 100), (today(), 105)]

    def known_on(day):
        return conn.execute("SELECT value FROM observations_as_of('s', 'units', %s)", [day]).fetchall()

    assert known_on(PUBLISHED - timedelta(days=1)) == []
    assert known_on(PUBLISHED) == [(100,)]
    assert known_on(today()) == [(105,)]
    # A second change on the same day, here back to the original, updates today's version.
    store.save(conn, "s", [obs(100)])
    assert versions(conn) == [(PUBLISHED, 100), (today(), 100)]


def test_versions_dated_by_the_source_keep_their_dates(conn):
    restated = date(2025, 3, 8)
    both = [obs(100), obs(90, restated)]
    assert store.save(conn, "s", both) == 2
    assert store.save(conn, "s", both) == 0
    assert versions(conn) == [(PUBLISHED, 100), (restated, 90)]


@pytest.mark.parametrize(
    "bad",
    [obs(float("nan")), obs(float("inf")), obs(None), obs(1, DAY - timedelta(days=1)), obs(1, None)],
)
def test_bad_values_are_refused_and_nothing_is_kept(conn, bad):
    with pytest.raises(psycopg.errors.IntegrityError):
        store.save(conn, "s", [obs(1, entity="GOOD"), bad])
    assert versions(conn) == []


def test_two_values_for_one_key_is_an_error(conn):
    with pytest.raises(ValueError, match="different values"):
        store.save(conn, "s", [obs(1), obs(2)])


def test_a_new_source_loads_fast_after_a_big_one(conn):
    """Postgres knows nothing about names added since its last ANALYZE, and must not
    fall back to comparing every incoming row with every stored one."""

    def rows(metric, entities):
        return [
            Observation(metric, f"{metric}-{entity}", day, day, 1.0)
            for entity in range(entities)
            for day in (date(2015, 1, 1) + timedelta(days=n) for n in range(1000))
        ]

    store.save(conn, "first", rows("transits", 100))
    conn.execute("ANALYZE observations, series")
    conn.execute("SET statement_timeout = '5s'")
    assert store.save(conn, "second", rows("views", 10)) == 10_000
    assert store.save(conn, "second", rows("views", 10)) == 0


def test_a_million_rows_read_fast(conn):
    begun = time.monotonic()
    rows = (
        Observation("units", f"E{entity}", day, day, 1.0)
        for entity in range(30)
        for day in (date(2015, 1, 1) + timedelta(days=n) for n in range(2700))
    )
    assert store.save(conn, "bulk", rows) == 81_000  # the size of the largest planned source
    print(f"\nwrite 81k rows: {time.monotonic() - begun:.2f} s")

    conn.execute("INSERT INTO series (source, metric, entity) SELECT 'big', 'm' || i % 10, 'e' || i FROM generate_series(1, 250) i")
    conn.execute(
        "INSERT INTO observations SELECT id, d, d + 7, random() FROM series,"
        " generate_series(date '2010-01-01', date '2010-01-01' + 3999, '1 day') AS g(t), LATERAL (SELECT t::date AS d) x"
        " WHERE source = 'big'"
    )
    conn.execute("ANALYZE observations, series")
    assert conn.execute("SELECT count(*) FROM observations").fetchone()[0] >= 1_000_000
    queries = {
        "one metric, 25 entities, 11 years, as of a date": "SELECT * FROM observations_as_of('big', 'm3', '2020-01-01')",
        "one entity": "SELECT * FROM observation_versions WHERE source = 'big' AND entity = 'e7'",
        "monthly average over everything": "SELECT date_trunc('month', observed_date), avg(value) FROM observations GROUP BY 1",
    }
    for name, query in queries.items():
        begun = time.monotonic()
        assert conn.execute(query).fetchall()
        elapsed = time.monotonic() - begun
        print(f"{name}: {elapsed:.3f} s")
        assert elapsed < 1
