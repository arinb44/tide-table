"""Lesson 8. A source allows 2 jobs at once, one is running, and 8 workers want the last slot."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier

from pipeline import queue
from pipeline.db import connect

from scratch import fresh

ROUNDS = 20
DAY = date(2024, 1, 1)
barrier = Barrier(8)  # lets all 8 go at the same moment

# The heart of queue.claim, without the lock before it.
WITHOUT_LOCK = """
    UPDATE jobs SET status = 'running', lease_expires_at = now() + interval '60 seconds'
    WHERE id = (
        SELECT id FROM jobs WHERE status = 'queued'
          AND source NOT IN (SELECT source FROM jobs WHERE status = 'running' GROUP BY source HAVING count(*) >= 2)
        ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED)"""


def without_lock(_) -> None:
    with connect() as conn:
        barrier.wait()
        conn.execute(WITHOUT_LOCK)


def with_lock(_) -> None:
    with connect() as conn:
        barrier.wait()
        queue.claim(conn, "practice")


with fresh() as conn, ThreadPoolExecutor(8) as pool:
    for claim in (without_lock, with_lock):
        most = 0
        for _ in range(ROUNDS):
            conn.execute("TRUNCATE jobs")
            for _ in range(20):
                queue.enqueue(conn, "practice", DAY, DAY)
            queue.claim(conn, "practice")  # one is running, so one slot is left
            list(pool.map(claim, range(8)))
            most = max(most, conn.execute("SELECT count(*) FROM jobs WHERE status = 'running'").fetchone()[0])
        kept = "kept" if most == 2 else "broken"
        print(f"{claim.__name__}: limit {kept}, most jobs running at once {most}")
