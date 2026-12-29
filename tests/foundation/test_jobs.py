import os
import signal
from collections import Counter
from datetime import date, timedelta

import pytest

from pipeline import cli, connectors, queue, worker

D = date(2024, 1, 1)


def job(conn, job_id):
    row = conn.execute("SELECT status, attempts, last_error FROM jobs WHERE id = %s", [job_id])
    return row.fetchone()


def all_done(conn, n):
    return lambda: conn.execute("SELECT count(*) FROM jobs WHERE status = 'succeeded'").fetchone()[0] == n


def test_100_jobs_and_4_worker_processes_run_each_job_once(conn, fakes, start_worker, wait_for):
    days = [D + timedelta(days=n) for n in range(100)]
    for day in days:
        queue.enqueue(conn, "good", day, day)
    for _ in range(4):
        start_worker()
    wait_for(all_done(conn, 100))
    assert Counter(fakes.read_text().split()) == {str(day): 1 for day in days}
    assert conn.execute("SELECT max(attempts) FROM jobs").fetchone() == (1,)
    assert conn.execute("SELECT count(DISTINCT worker) FROM jobs").fetchone() == (4,)
    assert conn.execute("SELECT count(*) FROM observations").fetchone() == (200,)


def test_job_of_a_killed_worker_is_retried_and_completes(conn, fakes, start_worker, wait_for, monkeypatch):
    monkeypatch.setenv("PIPELINE_LEASE_SECONDS", "1")
    monkeypatch.setenv("FAKE_SECONDS", "60")
    job_id = queue.enqueue(conn, "slow", D, D)
    victim = start_worker()
    wait_for(fakes.exists)
    os.kill(victim.pid, signal.SIGKILL)
    victim.wait()
    start_worker()
    wait_for(all_done(conn, 1))
    status, attempts, error = job(conn, job_id)
    assert (status, attempts) == ("succeeded", 2)
    assert f":{victim.pid} stopped responding" in error


def test_a_job_longer_than_its_lease_is_not_taken_by_another_worker(conn, fakes, start_worker, wait_for, monkeypatch):
    monkeypatch.setenv("PIPELINE_LEASE_SECONDS", "1")
    monkeypatch.setenv("FAKE_SECONDS", "3")
    job_id = queue.enqueue(conn, "slow", D, D)
    start_worker(), start_worker()
    wait_for(all_done(conn, 1))
    assert job(conn, job_id) == ("succeeded", 1, None)


def test_stopping_a_worker_politely_hands_its_job_back_at_once(conn, fakes, start_worker, wait_for, monkeypatch):
    monkeypatch.setenv("FAKE_SECONDS", "60")
    job_id = queue.enqueue(conn, "slow", D, D)
    process = start_worker()
    wait_for(fakes.exists)
    process.terminate()
    assert process.wait(timeout=10) == 130
    assert job(conn, job_id)[:2] == ("queued", 1)


def test_a_worker_that_lost_its_lease_cannot_finish_the_job(conn, fakes, monkeypatch):
    monkeypatch.setattr(queue, "LEASE_SECONDS", -1)  # expires at once
    job_id = queue.enqueue(conn, "good", D, D)
    stale = queue.claim(conn, "sleepy")
    monkeypatch.setattr(queue, "RETRY_SECONDS", 0)
    monkeypatch.setattr(queue, "LEASE_SECONDS", 60)
    current = queue.claim(conn, "other")
    assert (current.id, current.attempts) == (job_id, 2)
    with pytest.raises(queue.LeaseLost):
        queue.complete(conn, stale, 0)
    queue.fail(conn, stale, "too late")
    assert job(conn, job_id)[0] == "running"
    queue.complete(conn, current, 0)
    assert job(conn, job_id)[0] == "succeeded"


def test_a_job_whose_workers_keep_dying_fails_for_good(conn, fakes, monkeypatch):
    monkeypatch.setattr(queue, "LEASE_SECONDS", -1)
    monkeypatch.setattr(queue, "RETRY_SECONDS", 0)
    job_id = queue.enqueue(conn, "good", D, D)
    for _ in range(4):
        assert queue.claim(conn, "w")
    assert queue.claim(conn, "w") is None
    assert job(conn, job_id) == ("failed", 4, "worker w stopped responding")


def test_retry_waits_longer_each_time(conn, fakes, monkeypatch):
    monkeypatch.setattr(queue, "RETRY_SECONDS", 100)
    job_id = queue.enqueue(conn, "broken", D, D)
    waits = []
    for _ in range(3):
        conn.execute("UPDATE jobs SET run_at = now()")
        worker.run_next(conn)
        waits.append(conn.execute("SELECT extract(epoch FROM run_at - now()) FROM jobs").fetchone()[0])
        assert queue.claim(conn, "w") is None  # not due yet
    assert [round(float(wait) / 100) for wait in waits] == [1, 2, 4]
    assert job(conn, job_id)[0] == "queued"


def test_ingest_all_survives_failing_and_disabled_sources(conn, fakes, capsys):
    argv = ["ingest", "--all", "--start", "2024-01-01", "--end", "2024-01-31"]
    for _ in range(2):  # the second run proves reruns add nothing
        with pytest.raises(SystemExit) as stop:
            cli.main(argv)
        assert stop.value.code == 1
        out = capsys.readouterr().out
        assert "broken: failed, ValueError: source exploded" in out
        assert "unloadable: failed, ModuleNotFoundError" in out
        assert "keyed: skipped, not set: FAKE_API_KEY" in out
        assert "good: succeeded" in out
    assert "good: succeeded, 0 rows" in out
    # Only `good` and `slow` left data: nothing from the failed attempts of `broken` stayed.
    assert conn.execute("SELECT source, count(*) FROM observation_versions GROUP BY 1 ORDER BY 1").fetchall() == [("good", 62), ("slow", 1)]
    assert conn.execute(
        "SELECT 1 FROM observation_versions GROUP BY source, metric, entity, observed_date, available_date HAVING count(*) > 1"
    ).fetchall() == []
    cli.main(["status"])
    assert "source exploded" in capsys.readouterr().out


def test_api_keys_are_not_stored_in_errors(conn, fakes, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_API_KEY", "s3cret")
    job_id = queue.enqueue(conn, "keyed", D, D)
    worker.run_next(conn)
    error = job(conn, job_id)[2]
    assert "key=***" in error and "s3cret" not in error


def test_discovery_finds_modules_and_ignores_helpers(fakes):
    assert connectors.names() == ["broken", "good", "keyed", "slow", "unloadable"]


def test_ingest_loads_history_once_and_then_only_recent_days(conn):
    def finish(source, start, end, part, status="succeeded"):
        job = queue.enqueue(conn, source, start, end, part)
        conn.execute("UPDATE jobs SET status = %s WHERE id = %s", [status, job])

    end = date(2026, 12, 27)
    assert cli._start(conn, "s", "A", end) == cli.DEFAULT_START
    finish("s", cli.DEFAULT_START, date(2026, 1, 1), "A", status="failed")
    finish("s", date(2026, 6, 1), end, "A")  # recent days only, so the history is still missing
    assert cli._start(conn, "s", "A", end) == cli.DEFAULT_START
    finish("s", cli.DEFAULT_START, date(2026, 6, 1), "A")
    assert cli._start(conn, "s", "A", end) == date(2026, 6, 1) - cli.OVERLAP
    assert cli._start(conn, "s", "A", date(2020, 1, 1)) == cli.DEFAULT_START  # asked for old days
    assert cli._start(conn, "s", "a new ticker", end) == cli.DEFAULT_START
    assert cli._start(conn, "s", None, end) == cli.DEFAULT_START


def test_a_jobs_duration_includes_the_download(conn):
    """now() is the start of the transaction, which begins before the download."""
    queue.enqueue(conn, "s", D, D)
    claimed = queue.claim(conn, "w")
    with conn.transaction():
        conn.execute("SELECT pg_sleep(0.2)")
        queue.complete(conn, claimed, 0)
    assert conn.execute("SELECT finished_at - started_at FROM jobs").fetchone()[0] >= timedelta(seconds=0.2)
