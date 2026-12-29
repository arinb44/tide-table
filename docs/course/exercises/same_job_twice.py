"""Lesson 6. Four workers take 20 jobs from one table: carelessly, and with queue.claim."""

import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from pipeline import queue
from pipeline.db import connect

from scratch import fresh

DAY = date(2024, 1, 1)


def careless(_) -> list[int]:
    """Look for a job, then mark it. Another worker can look in between."""
    done = []
    with connect() as conn:
        while row := conn.execute("SELECT id FROM jobs WHERE status = 'queued' ORDER BY id LIMIT 1").fetchone():
            time.sleep(0.005)
            conn.execute("UPDATE jobs SET status = 'running' WHERE id = %s", row)
            done.append(row[0])
    return done


def careful(_) -> list[int]:
    done = []
    with connect() as conn:
        while conn.execute("SELECT 1 FROM jobs WHERE status = 'queued' LIMIT 1").fetchone():
            if job := queue.claim(conn, "practice"):
                time.sleep(0.005)
                queue.complete(conn, job, 0)
                done.append(job.id)
    return done


with fresh() as conn:
    for worker in (careless, careful):
        conn.execute("TRUNCATE jobs")
        for _ in range(20):
            queue.enqueue(conn, "practice", DAY, DAY)
        with ThreadPoolExecutor(4) as pool:
            taken = Counter(job for jobs in pool.map(worker, range(4)) for job in jobs)
        twice = sum(times > 1 for times in taken.values())
        print(f"{worker.__name__}: {len(taken)} jobs, {twice} of them taken more than once")
