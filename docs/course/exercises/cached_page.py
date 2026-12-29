"""Lesson 9. The slowest question of the dashboard, asked twice. Only reads your real database."""

import time

from pipeline.analysis import lead_lag
from pipeline.dashboard import common

for attempt in ("first", "second"):
    begun = time.perf_counter()
    common.query(lead_lag.lead_lag)
    print(f"{attempt} time: {time.perf_counter() - begun:.3f} s")
