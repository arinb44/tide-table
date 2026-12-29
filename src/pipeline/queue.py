"""A job queue in one Postgres table (see migrations/002_jobs.sql and 003_job_parts.sql).

Claiming is a lease. A worker owns a job until lease_expires_at and keeps pushing that
time forward while it works. If the worker dies, the pushing stops, the lease runs out,
and the next worker to look for work puts the job back in the queue.

A source runs at most MAX_PARALLEL jobs at once, so many workers do not flood one website.
There is no separate counter to go wrong: the slots in use are the source's running jobs,
so a dead worker's slot is freed when its lease runs out.
"""

import os
from datetime import date
from typing import NamedTuple

import psycopg
from psycopg.rows import class_row
from psycopg.types.json import Jsonb

import pipeline.db  # noqa: F401  (loads .env before the settings below are read)
from pipeline import connectors

LEASE_SECONDS = float(os.environ.get("PIPELINE_LEASE_SECONDS", 60))
RETRY_SECONDS = float(os.environ.get("PIPELINE_RETRY_SECONDS", 15))


class Job(NamedTuple):
    id: int
    source: str
    start_date: date
    end_date: date
    part: str | None
    attempts: int

    @property
    def name(self) -> str:
        return f"{self.source} {self.part}" if self.part else self.source


class LeaseLost(Exception):
    """This worker was presumed dead and its job was handed on."""


def enqueue(conn: psycopg.Connection, source: str, start: date, end: date, part: str | None = None) -> int:
    return conn.execute(
        "INSERT INTO jobs (source, start_date, end_date, part) VALUES (%s, %s, %s, %s) RETURNING id",
        [source, start, end, part],
    ).fetchone()[0]


def claim(conn: psycopg.Connection, worker: str, only: list[int] | None = None) -> Job | None:
    """Take the next due job whose source has a free slot, or None.

    `only` limits the choice to those job ids.
    """
    _requeue_abandoned(conn)
    limits = {source: connectors.max_parallel(source) for source in connectors.names()}
    with conn.transaction(), conn.cursor(row_factory=class_row(Job)) as cur:
        # Two workers could both count one free slot and both take it, so claims go one at a
        # time. The lock must be its own statement: a statement sees the data as it was when
        # it began, so only one begun after the wait counts the previous worker's claim.
        # The timeout frees the lock if this process freezes before the commit.
        # shortcut: one lock for all sources, use one per source if claims ever queue up.
        cur.execute(
            "SELECT set_config('idle_in_transaction_session_timeout', '10s', true),"
            " pg_advisory_xact_lock(hashtext('pipeline claim'))"
        )
        return cur.execute(
            """
            UPDATE jobs
            SET status = 'running', attempts = attempts + 1, worker = %(worker)s,
                started_at = now(), lease_expires_at = now() + %(lease)s * interval '1 second'
            WHERE id = (
                SELECT id FROM jobs
                WHERE status = 'queued' AND run_at <= now()
                  AND (%(only)s::bigint[] IS NULL OR id = ANY(%(only)s))
                  AND source NOT IN (
                      SELECT source FROM jobs WHERE status = 'running' GROUP BY source
                      HAVING count(*) >= coalesce((%(limits)s ->> source)::int, %(default_limit)s)
                  )
                ORDER BY run_at, id
                LIMIT 1
                FOR UPDATE SKIP LOCKED
            )
            RETURNING id, source, start_date, end_date, part, attempts
            """,
            {
                "worker": worker,
                "lease": LEASE_SECONDS,
                "only": only,
                "limits": Jsonb(limits),
                "default_limit": connectors.DEFAULT_MAX_PARALLEL,
            },
        ).fetchone()


def extend_lease(conn: psycopg.Connection, job: Job) -> None:
    conn.execute(
        "UPDATE jobs SET lease_expires_at = now() + %s * interval '1 second'"
        " WHERE id = %s AND status = 'running' AND attempts = %s",
        [LEASE_SECONDS, job.id, job.attempts],
    )


def complete(conn: psycopg.Connection, job: Job, rows_written: int) -> None:
    """Mark the job done. Call it in the transaction that writes the data.

    Every claim raises `attempts`, so matching on it proves the job is still ours. If it
    is not, raising here rolls the data back too: only one worker can ever finish a job.
    """
    updated = conn.execute(
        "UPDATE jobs SET status = 'succeeded', finished_at = clock_timestamp(), rows_written = %s,"
        " lease_expires_at = NULL WHERE id = %s AND status = 'running' AND attempts = %s",
        [rows_written, job.id, job.attempts],
    )
    if updated.rowcount == 0:
        raise LeaseLost(f"job {job.id} was handed to another worker")


# Retry after 1x, 2x, 4x... RETRY_SECONDS, or give up once the attempts are used.
_RETRY_OR_FAIL = """
    UPDATE jobs
    SET status = CASE WHEN attempts < max_attempts THEN 'queued' ELSE 'failed' END,
        finished_at = CASE WHEN attempts < max_attempts THEN NULL ELSE now() END,
        run_at = now() + %(retry)s * 2 ^ (attempts - 1) * interval '1 second',
        lease_expires_at = NULL,
        last_error = {error}
    WHERE status = 'running' AND {condition}
"""


def fail(conn: psycopg.Connection, job: Job, error: str) -> None:
    conn.execute(
        _RETRY_OR_FAIL.format(error="%(error)s", condition="id = %(id)s AND attempts = %(attempts)s"),
        {"retry": RETRY_SECONDS, "error": error, "id": job.id, "attempts": job.attempts},
    )


def _requeue_abandoned(conn: psycopg.Connection) -> None:
    conn.execute(
        _RETRY_OR_FAIL.format(
            error="'worker ' || worker || ' stopped responding'",
            condition="lease_expires_at < now()",
        ),
        {"retry": RETRY_SECONDS},
    )
