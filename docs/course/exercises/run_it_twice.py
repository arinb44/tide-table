"""Lesson 4. Saving the same data twice, and a source that rescales its whole history."""

from datetime import date, timedelta

from pipeline import store
from pipeline.connectors import Observation

from scratch import fresh

DAYS = [date(2020, 1, 1) + timedelta(days=n) for n in range(2000)]
DIVIDEND = 0.005  # half a percent of the price, paid on the last day


def prices(scale) -> list[Observation]:
    return [Observation("adj_close_usd", "ABC", day, day, round(100 * scale(day), 6)) for day in DAYS]


with fresh() as conn:
    before = prices(lambda day: 1)
    print("first run: ", store.save(conn, "example", before), "rows added or changed")
    print("second run:", store.save(conn, "example", before), "rows added or changed")

    noisy = [row._replace(value=row.value + 1e-9) for row in before]
    print("the same prices with invisible noise:", store.save(conn, "example", noisy), "rows added or changed")

    # Backwards, as Yahoo does it: today's price stays, every earlier one is scaled down.
    backwards = prices(lambda day: 1 if day == DAYS[-1] else 1 - DIVIDEND)
    print("a dividend, scaled backwards:", store.save(conn, "backwards", before) and store.save(conn, "backwards", backwards), "rows changed")
    # Forwards, as this project does it: the past stays, and the price grows from the dividend on.
    forwards = prices(lambda day: 1 + DIVIDEND if day == DAYS[-1] else 1)
    print("a dividend, scaled forwards: ", store.save(conn, "forwards", before) and store.save(conn, "forwards", forwards), "rows changed")
