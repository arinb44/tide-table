"""Claims jobs and runs them. Start as many worker processes as you like."""

import logging
import os
import socket
import threading
import time
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from types import ModuleType

import psycopg

from pipeline import connectors, queue, store
from pipeline.db import connect

log = logging.getLogger(__name__)
POLL_SECONDS = 0.5


def run_forever() -> None:
    while True:
        try:
            with connect() as conn:
                while True:
                    if not run_next(conn):
                        time.sleep(POLL_SECONDS)
        # The second error means this process froze during a claim (see queue.claim).
        except (psycopg.OperationalError, psycopg.errors.IdleInTransactionSessionTimeout) as error:
            log.warning("database unavailable, trying again in 5 s: %s", error)
            time.sleep(5)


def run_until_done(conn: psycopg.Connection, job_ids: list[int]) -> None:
    """Work on these jobs until each has succeeded or failed, whoever runs them."""
    unfinished = "SELECT 1 FROM jobs WHERE id = ANY(%s) AND status IN ('queued', 'running') LIMIT 1"
    while conn.execute(unfinished, [job_ids]).fetchone():
        if not run_next(conn, job_ids):
            time.sleep(POLL_SECONDS)


def run_next(conn: psycopg.Connection, only: list[int] | None = None) -> bool:
    """Claim and run one job. Returns False if none was due."""
    job = queue.claim(conn, f"{socket.gethostname()}:{os.getpid()}", only)
    if job is None:
        return False
    log.info("job %s %s: started, attempt %s", job.id, job.name, job.attempts)
    try:
        with _keep_lease(job):
            module = connectors.load(job.source)
            if missing := connectors.missing_env(module):
                raise RuntimeError(f"not set: {', '.join(missing)}")
            # One transaction: the data and the "succeeded" mark appear together or not at all.
            with conn.transaction():
                rows = store.save(conn, job.source, _fetch(module, job))
                queue.complete(conn, job, rows)
        log.info("job %s %s: succeeded, %s rows added or changed", job.id, job.name, rows)
    except BaseException as error:  # also Ctrl-C, so the job goes back at once
        reason = redact(job.source, traceback.format_exc())
        log.error("job %s %s: %s", job.id, job.name, reason.strip().splitlines()[-1])
        queue.fail(conn, job, reason)
        if not isinstance(error, Exception):
            raise
    return True


def _fetch(module: ModuleType, job: queue.Job) -> Iterator[connectors.Observation]:
    # A job without a part covers the whole source, even if the source has parts: that is
    # how `ingest` falls back when it cannot list them.
    for part in [job.part] if job.part else connectors.parts(module):
        yield from module.fetch(job.start_date, job.end_date, *([part] if part else []))


@contextmanager
def _keep_lease(job: queue.Job) -> Iterator[None]:
    """Extend the job's lease from a second thread and connection while the block runs."""
    done = threading.Event()

    def beat() -> None:
        while not done.wait(queue.LEASE_SECONDS / 3):
            try:
                with connect() as conn:
                    queue.extend_lease(conn, job)
            except psycopg.Error as error:  # two more tries before the lease runs out
                log.warning("job %s: could not extend the lease: %s", job.id, error)

    thread = threading.Thread(target=beat, daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join()


def redact(source: str, text: str) -> str:
    """API keys often sit in URLs, and URLs end up in error messages."""
    try:
        secrets = [os.environ.get(name) for name in getattr(connectors.load(source), "REQUIRED_ENV", ())]
    except Exception:  # the module does not even import, so it never used a key
        return text
    for secret in filter(None, secrets):
        text = text.replace(secret, "***")
    return text
