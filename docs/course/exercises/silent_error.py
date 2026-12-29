"""Lesson 10. A failed job that says so, and a wrong number that does not."""

from datetime import date

import pandas as pd

from pipeline import queue
from pipeline.analysis import signals

from scratch import fresh

DAY = date(2024, 1, 1)

with fresh() as conn:
    queue.RETRY_SECONDS = 0
    queue.enqueue(conn, "example", DAY, DAY, "PORT")
    while job := queue.claim(conn, "practice"):
        queue.fail(conn, job, "Traceback ...\nValueError: PORT: no rows from 2024-01-01")
    status, attempts, error = conn.execute("SELECT status, attempts, last_error FROM jobs").fetchone()
    print(f"loud: {status} after {attempts} attempts, {error.splitlines()[-1]}")

days = pd.date_range("2026-11-01", "2026-12-20")
ships = pd.DataFrame({"strait": 50.0, "port": 50.0}, index=days)
ships.loc["2026-12-05":, "port"] = 20.0  # the port slows down
ships.loc["2026-12-19":, "port"] = float("nan")  # and is published two days later than the strait
slides = ships.rolling(signals.WINDOW, min_periods=signals.FEWEST_DAYS).mean()  # the first version
stops = signals.smooth(ships)  # today's version
for name, table in (("slides", slides), ("stops ", stops)):
    port = table["port"].dropna()
    print(f"silent: the average {name} on {port.index[-1].date()} at {port.iloc[-1]:.1f} ships a day")
