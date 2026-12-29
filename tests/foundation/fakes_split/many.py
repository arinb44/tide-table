"""40 parts, at most 2 at once. Logs when each part starts and ends."""

import os
import time

from pipeline.connectors import Observation
from pipeline.connectors._log import record

MAX_PARALLEL = 2


def parts():
    return [f"P{n:02}" for n in range(40)]


def fetch(start, end, part):
    record(f"start-{part}")
    time.sleep(float(os.environ["FAKE_SECONDS"]))
    yield Observation("units", part, start, end, 1.0)
    record(f"end-{part}")
