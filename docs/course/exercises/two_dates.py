"""Lesson 3. A value has two dates: the day it describes, and the day people could know it."""

from datetime import date

from pipeline import store
from pipeline.connectors import Observation, portwatch

from scratch import fresh

DAY = date(2024, 3, 1)

with fresh() as conn:
    store.save(conn, "example", [
        Observation("ships", "Suez Canal", DAY, date(2024, 3, 10), 40),  # first published
        Observation("ships", "Suez Canal", DAY, date(2024, 6, 1), 55),  # corrected in June
    ])
    for standing_at in (date(2024, 3, 5), date(2024, 4, 1), date(2024, 7, 1)):
        known = conn.execute("SELECT value FROM observations_as_of('example', 'ships', %s)", [standing_at]).fetchall()
        print(f"on {standing_at} the ships of {DAY} were known as: {known[0][0] if known else 'nothing yet'}")

for day in (date(2021, 6, 1), date(2024, 6, 1)):
    available = max(day + portwatch.LAG, portwatch._public_since("Suez Canal", "transits_total"))
    print(f"ships of {day}: with the lag alone {day + portwatch.LAG}, really public {available}")
