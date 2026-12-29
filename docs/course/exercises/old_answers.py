"""Lesson 9. A cache with a time limit: fast, and for a while out of date."""

import time
from datetime import date

from pipeline import store
from pipeline.connectors import Observation

from scratch import fresh

KEEP = 1.0  # seconds; the dashboard keeps answers for 600
DAY = date(2024, 3, 1)
cache = {}


def ships(conn) -> float:
    """The number of ships, from the cache if the answer there is young enough."""
    if "ships" in cache and time.monotonic() - cache["ships"][0] < KEEP:
        return cache["ships"][1]
    answer = conn.execute("SELECT value FROM observations_as_of('example', 'ships')").fetchone()[0]
    cache["ships"] = time.monotonic(), answer
    return answer


with fresh() as conn:
    store.save(conn, "example", [Observation("ships", "Suez Canal", DAY, DAY, 40)])
    print("before the change:", ships(conn))
    store.save(conn, "example", [Observation("ships", "Suez Canal", DAY, DAY, 41)])
    print("just after:       ", ships(conn))
    time.sleep(KEEP)
    print("a moment later:   ", ships(conn))
