"""Sources split into parts, and the cap on how many of their jobs run at once."""

import os
import signal
import statistics
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from threading import Barrier

import pytest

from pipeline import cli, connectors, db, queue, worker

D = date(2024, 1, 1)


@pytest.fixture(autouse=True)
def split_fakes(fakes, monkeypatch):
    """Adds the connectors in fakes_split/ to those in fakes/."""
    monkeypatch.setattr(connectors, "__path__", [str(Path(__file__).parent / "fakes_split"), *connectors.__path__])


def enqueue_many(conn):
    for part in connectors.parts(connectors.load("many")):
        queue.enqueue(conn, "many", D, D, part)


def unfinished(conn, source):
    return conn.execute(
        "SELECT count(*) FROM jobs WHERE source = %s AND status <> 'succeeded'", [source]
    ).fetchone()[0]


def ingest(source):
    with pytest.raises(SystemExit) as stop:
        cli.main(["ingest", source, "--start", "2024-01-01", "--end", "2024-01-01"])
    return stop.value.code


def test_4_worker_processes_share_a_source_within_its_cap(conn, fakes, start_worker, wait_for, monkeypatch):
    monkeypatch.setenv("FAKE_SECONDS", "0.1")
    enqueue_many(conn)
    for _ in range(20):  # queued behind all of `many`
        queue.enqueue(conn, "good", D, D)
    for _ in range(4):
        start_worker()
    wait_for(lambda: unfinished(conn, "good") == 0)
    assert unfinished(conn, "many") > 0  # a source at its cap did not hold up the other one
    wait_for(lambda: unfinished(conn, "many") == 0)

    events = [line for line in fakes.read_text().split() if line.startswith(("start-", "end-"))]
    assert Counter(events) == {f"{event}-P{n:02}": 1 for n in range(40) for event in ("start", "end")}
    running = most = 0
    for event in events:
        running += 1 if event.startswith("start-") else -1
        most = max(most, running)
    assert most == 2
    assert conn.execute("SELECT count(DISTINCT worker) FROM jobs WHERE source = 'many'").fetchone()[0] > 1
    assert conn.execute("SELECT max(attempts) FROM jobs").fetchone() == (1,)


def test_the_last_slot_goes_to_only_one_of_many_simultaneous_claims(conn):
    enqueue_many(conn)
    barrier = Barrier(8)

    def claim(_):
        with db.connect() as own:
            barrier.wait()
            return queue.claim(own, "w")

    with ThreadPoolExecutor(8) as pool:
        for _ in range(15):
            conn.execute("UPDATE jobs SET status = 'queued', lease_expires_at = NULL")
            assert queue.claim(conn, "w")
            assert sum(job is not None for job in pool.map(claim, range(8))) == 1


def test_slots_of_killed_workers_are_freed(conn, fakes, start_worker, wait_for, monkeypatch):
    monkeypatch.setenv("PIPELINE_LEASE_SECONDS", "1")
    monkeypatch.setenv("FAKE_SECONDS", "60")
    enqueue_many(conn)
    victims = [start_worker(), start_worker()]
    wait_for(lambda: fakes.exists() and fakes.read_text().count("start-") == 2)  # both slots taken
    for victim in victims:
        os.kill(victim.pid, signal.SIGKILL)
        victim.wait()
    monkeypatch.setenv("FAKE_SECONDS", "0")
    start_worker()
    wait_for(lambda: unfinished(conn, "many") == 0)
    assert conn.execute("SELECT count(*) FROM jobs WHERE attempts = 2").fetchone() == (2,)
    assert conn.execute("SELECT count(*) FROM observations").fetchone() == (40,)


def test_a_bad_part_fails_alone_and_is_named(conn, capsys):
    for rows in (2, 0):  # the second run adds nothing
        assert ingest("one_bad") == 1
        assert capsys.readouterr().out.splitlines() == [
            f"one_bad: 2 of 3 parts succeeded, {rows} rows added or changed",
            "  BAD: failed, ValueError: no such ticker",
        ]
    assert conn.execute("SELECT entity FROM observation_versions ORDER BY 1").fetchall() == [("AAA",), ("CCC",)]
    cli.main(["status"])
    assert "one_bad  BAD   failed  4/4" in capsys.readouterr().out


def test_many_good_parts_print_one_line(conn, capsys, caplog):
    assert ingest("many") == 0
    assert capsys.readouterr().out == "many: 40 of 40 parts succeeded, 40 rows added or changed\n"


def test_a_failing_list_of_parts_is_recorded_and_others_still_run(conn, capsys):
    with pytest.raises(SystemExit) as stop:
        cli.main(["ingest", "--all", "--start", "2024-01-01", "--end", "2024-01-01"])
    assert stop.value.code == 1
    out = capsys.readouterr().out
    assert "unlistable: failed, ConnectionError: list of parts unavailable" in out
    assert "many: 40 of 40 parts succeeded" in out and "good: succeeded" in out
    cli.main(["status"])
    assert "list of parts unavailable" in capsys.readouterr().out


def test_a_job_without_a_part_fetches_every_part(conn):
    queue.enqueue(conn, "many", D, D)
    worker.run_next(conn)
    assert conn.execute("SELECT status, rows_written FROM jobs").fetchone() == ("succeeded", 40)


@pytest.mark.parametrize("parts", [[], [""], [7], [None]])
def test_unusable_parts_are_an_error(monkeypatch, parts):
    many = connectors.load("many")
    monkeypatch.setattr(many, "parts", lambda: parts)
    with pytest.raises(ValueError, match="non-empty strings"):
        connectors.parts(many)


def test_a_cap_below_one_still_lets_jobs_run(monkeypatch):
    monkeypatch.setattr(connectors.load("many"), "MAX_PARALLEL", 0)
    assert connectors.max_parallel("many") == 1


def test_claiming_stays_fast_with_many_jobs(conn):
    conn.execute(
        """
        INSERT INTO jobs (source, start_date, end_date, part, status)
        SELECT 'good', %(day)s, %(day)s, n, 'succeeded' FROM generate_series(1, 20000) n
        UNION ALL
        -- The worst order: every claim must step over 1,900 jobs of a source at its cap.
        SELECT 'many', %(day)s, %(day)s, n, 'queued' FROM generate_series(1, 1900) n
        UNION ALL
        SELECT 'good', %(day)s, %(day)s, n, 'queued' FROM generate_series(1, 100) n
        """,
        {"day": D},
    )
    ids = [id for (id,) in conn.execute("SELECT id FROM jobs WHERE status = 'queued'")]
    assert queue.claim(conn, "w").source == queue.claim(conn, "w").source == "many"
    for only in (None, ids):  # as `pipeline worker` and as `pipeline ingest`
        times = []
        for _ in range(40):
            began = time.perf_counter()
            job = queue.claim(conn, "w", only)
            times.append(time.perf_counter() - began)
            assert job.source == "good"
            queue.complete(conn, job, 0)
        print(f"median claim: {statistics.median(times) * 1000:.1f} ms")
        assert statistics.median(times) < 0.020


def test_migrating_a_database_that_already_holds_jobs(conn):
    conn.execute("CREATE SCHEMA before_parts")
    conn.execute("SET search_path = before_parts")
    try:
        conn.execute("CREATE TABLE schema_migrations (name text PRIMARY KEY, applied_at timestamptz DEFAULT now())")
        for name in ("001_observations.sql", "002_jobs.sql"):
            conn.execute((db.ROOT / "migrations" / name).read_text())
            conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", [name])
        conn.execute("INSERT INTO jobs (source, start_date, end_date) VALUES ('good', %s, %s)", [D, D])
        assert db.migrate(conn)[0] == "003_job_parts.sql"
        assert db.migrate(conn) == []
        assert queue.claim(conn, "w")[1:] == ("good", D, D, None, 1)
    finally:
        conn.execute("SET search_path = public")
        conn.execute("DROP SCHEMA before_parts CASCADE")
