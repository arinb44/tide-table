"""The `pipeline` command."""

import argparse
import logging
import signal
import sys
from datetime import UTC, date, datetime, timedelta
from itertools import groupby
from pathlib import Path

import psycopg

from pipeline import connectors, queue, worker
from pipeline.connectors import _disruptions, _gdelt
from pipeline.db import connect, migrate

DEFAULT_START = date(2019, 1, 1)  # when IMF PortWatch data begins
# Asked for again on later runs, to pick up revisions and last year's figures in new filings.
OVERLAP = timedelta(days=400)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="pipeline")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="create or update the database tables")
    ingest = commands.add_parser("ingest", help="fetch one source, or all of them")
    which = ingest.add_mutually_exclusive_group(required=True)
    which.add_argument("source", nargs="?", help=f"one of: {', '.join(connectors.names()) or 'none yet'}")
    which.add_argument("--all", action="store_true", help="every source that is configured")
    ingest.add_argument("--start", type=date.fromisoformat, help=f"YYYY-MM-DD, default {DEFAULT_START} the first time, then only recent days")
    ingest.add_argument("--end", type=date.fromisoformat, default=datetime.now(UTC).date(), help="YYYY-MM-DD, default today")
    commands.add_parser("disruptions", help="refresh the named events that disturbed ports, such as storms")
    commands.add_parser("conflicts", help="fetch new days of news reports of military force, all since 2026 the first time")
    commands.add_parser("worker", help="run queued jobs until stopped; start several to go faster")
    commands.add_parser("status", help="show stored data, jobs and errors")
    reporting = commands.add_parser("report", help="write the findings report from the stored data")
    reporting.add_argument("--output", type=Path, help="the file to write, default docs/reports/<today>.md")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    try:
        if args.command == "worker":
            signal.signal(signal.SIGTERM, signal.default_int_handler)  # stop like Ctrl-C
            worker.run_forever()
        with connect() as conn:
            if args.command == "migrate":
                print("\n".join(f"applied {name}" for name in migrate(conn)) or "already up to date")
            elif args.command == "ingest":
                if args.start and args.start > args.end:
                    parser.error("--start is after --end")
                if args.source and args.source not in connectors.names():
                    parser.error(f"unknown source {args.source!r}; have: {', '.join(connectors.names())}")
                sys.exit(_ingest(conn, [args.source] if args.source else None, args.start, args.end))
            elif args.command == "disruptions":
                _disruptions.main()
            elif args.command == "conflicts":
                _gdelt.main()
            elif args.command == "report":
                from pipeline import report  # here, because pandas would slow down every other command

                print(f"wrote {report.write(conn, args.output)}")
            else:
                _status(conn)
    except KeyboardInterrupt:
        sys.exit(130)
    except (psycopg.errors.UndefinedTable, psycopg.errors.UndefinedColumn):
        sys.exit("The database tables are missing or out of date. Run: pipeline migrate")
    except RuntimeError as error:  # connect() found no settings
        sys.exit(str(error))
    except psycopg.OperationalError as error:
        sys.exit(f"{error}\nIs Postgres running? Start it with: docker compose up -d --wait")


def _start(conn: psycopg.Connection, source: str, part: str | None, end: date) -> date:
    """The whole history if this part was never fully loaded, otherwise only what may have changed.

    Counting from the last full load, not the last run, means a failed run leaves no hole.
    """
    loaded = conn.execute(
        "SELECT max(end_date) FROM jobs WHERE source = %s AND part IS NOT DISTINCT FROM %s"
        " AND status = 'succeeded' AND start_date <= %s",
        [source, part, DEFAULT_START],
    ).fetchone()[0]
    recent = loaded and loaded - OVERLAP
    return recent if recent and DEFAULT_START < recent <= end else DEFAULT_START


def _ingest(conn: psycopg.Connection, sources: list[str] | None, start: date | None, end: date) -> int:
    """Enqueue one job per source, or per part of it, and run them. Returns 1 if any failed."""
    job_ids = []
    for source in sources or connectors.names():
        try:
            module = connectors.load(source)
            if missing := connectors.missing_env(module):
                print(f"{source}: skipped, not set: {', '.join(missing)}")
                if sources:
                    return 1
                continue
            parts = connectors.parts(module)
        except Exception as error:
            # Enqueue it whole anyway: the job tries again and records what is wrong.
            print(f"{source}: cannot prepare: {worker.redact(source, _last_line(repr(error)))}")
            parts = [None]
        job_ids += [queue.enqueue(conn, source, start or _start(conn, source, part, end), end, part) for part in parts]

    worker.run_until_done(conn, job_ids)
    results = conn.execute(
        "SELECT source, part, status, coalesce(rows_written, 0), last_error FROM jobs WHERE id = ANY(%s) ORDER BY id",
        [job_ids],
    ).fetchall()
    failed = False
    for source, jobs in groupby(results, key=lambda row: row[0]):
        jobs = list(jobs)
        failures = [(part, _last_line(error)) for _, part, status, _, error in jobs if status == "failed"]
        failed = failed or bool(failures)
        rows = f"{sum(job[3] for job in jobs)} rows added or changed"
        if jobs[0][1] is None:  # one job for the whole source
            print(f"{source}: " + (f"failed, {failures[0][1]}" if failures else f"succeeded, {rows}"))
        else:
            print(f"{source}: {len(jobs) - len(failures)} of {len(jobs)} parts succeeded, {rows}")
            for part, reason in failures:
                print(f"  {part}: failed, {reason}")
    return int(failed)


def _status(conn: psycopg.Connection) -> None:
    _table(conn, "Stored data", """
        SELECT source, count(DISTINCT series_id) AS series, count(*) AS observations,
               max(observed_date) AS latest_observed, max(available_date) AS latest_available
        FROM observations JOIN series ON series.id = series_id GROUP BY source ORDER BY source""")
    _table(conn, "Jobs", """
        SELECT source, count(DISTINCT part) AS parts,
               count(*) FILTER (WHERE status = 'queued') AS queued,
               count(*) FILTER (WHERE status = 'running') AS running,
               count(*) FILTER (WHERE status = 'succeeded') AS succeeded,
               count(*) FILTER (WHERE status = 'failed') AS failed,
               to_char(max(finished_at) FILTER (WHERE status = 'succeeded'), 'YYYY-MM-DD HH24:MI TZ') AS last_success
        FROM jobs GROUP BY source ORDER BY source""")
    _table(conn, "Last 10 jobs with an error (full text: jobs.last_error)", """
        SELECT id, source, part, status, attempts || '/' || max_attempts AS attempts, last_error AS reason
        FROM jobs WHERE last_error IS NOT NULL ORDER BY id DESC LIMIT 10""")


def _table(conn: psycopg.Connection, title: str, query: str) -> None:
    cur = conn.execute(query)
    rows = [[column.name for column in cur.description]]
    rows += [["-" if cell is None else _last_line(str(cell)) for cell in row] for row in cur]
    widths = [max(map(len, column)) for column in zip(*rows)]
    print(f"\n{title}")
    for row in rows if len(rows) > 1 else [["none"]]:
        print("  " + "  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip())


def _last_line(text: str) -> str:
    """The last line of a traceback is the error itself."""
    return text.strip().splitlines()[-1] if text.strip() else ""
