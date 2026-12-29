"""A well-behaved source: two entities, one value per day, published two days later."""

import time
from datetime import timedelta

from pipeline.connectors import Observation
from pipeline.connectors._log import record

MAX_PARALLEL = 4


def fetch(start, end):
    record(f"{start}")
    time.sleep(0.02)
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        for entity in ("AAA", "BBB"):
            yield Observation("units", entity, day, day + timedelta(days=2), float(day.toordinal()))
