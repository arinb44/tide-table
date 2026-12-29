"""Lesson 12. What 10, 100 and 1,000 times the data would need, from your own database. Only reads."""

import sys

from pipeline.connectors import portwatch_ports, wikipedia
from pipeline.db import connect

with connect() as conn:
    rows, size = conn.execute("SELECT count(*), pg_total_relation_size('observations') FROM observations").fetchone()
    days = conn.execute("SELECT count(*) FROM observations WHERE observed_date BETWEEN '2026-11-01' AND '2026-11-30'").fetchone()[0] / 30
if not days:
    sys.exit("Your database is empty. Load it first, see README.md.")
each = size / rows
ports, articles = len(portwatch_ports.parts()), len(wikipedia.parts())
print(f"now: {rows:,} rows, {each:.0f} bytes each, about {days:,.0f} new rows a day")
print(f"doubles after {rows / days / 365:.0f} years at this pace")
print(f"{'times':>6} {'rows':>14} {'disk':>9} {'all ports':>11} {'all articles':>13}")
for times in (1, 10, 100, 1000):
    port_hours = times * ports * portwatch_ports.PAUSE / 3600
    article_hours = times * articles * wikipedia.PAUSE / 3600
    print(f"{times:>6} {times * rows:>14,} {times * size / 1e9:>6.1f} GB {port_hours:>9.1f} h {article_hours:>11.1f} h")
