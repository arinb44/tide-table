"""Takes FAKE_SECONDS on its first run and no time after that."""

import os
import time

from pipeline.connectors import Observation
from pipeline.connectors._log import record


def fetch(start, end):
    yield Observation("units", "AAA", start, end, 1.0)
    first = not os.path.exists(os.environ["FAKE_LOG"])
    record("run")
    if first:
        time.sleep(float(os.environ["FAKE_SECONDS"]))
