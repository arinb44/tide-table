"""Lesson 1. The simplest pipeline: read an answer, append its rows to a CSV file."""

import tempfile
from datetime import UTC, datetime
from pathlib import Path

from pipeline.connectors import yahoo
from pipeline.db import ROOT

# An answer in Yahoo's format with made-up prices, so nothing is downloaded: 20 February to 21 March 2024.
ANSWER = ROOT / "tests" / "connectors" / "fixtures" / "yahoo_WMT_SYNTHETIC.json"
FILE = Path(tempfile.mkdtemp()) / "prices.csv"


def run(stop_after: int | None = None) -> None:
    rows = [row for row in yahoo.parse(ANSWER.read_bytes(), "WMT", datetime.now(UTC)) if row.metric == "close_usd"]
    with FILE.open("a") as file:
        for row in rows[:stop_after]:  # stop_after plays the part of a crash
            file.write(f"{row.entity},{row.observed_date},{row.value}\n")


def show(what: str) -> None:
    lines = FILE.read_text().splitlines()
    print(f"{what}: {len(lines)} lines, {len(set(lines))} different days")


run()
show("after the first run ")
run()
show("after the second run")
FILE.unlink()
run(stop_after=9)
show("after a crash       ")
