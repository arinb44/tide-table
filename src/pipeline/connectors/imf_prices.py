"""Monthly commodity prices from the IMF's Primary Commodity Price System (PCPS).

Entity: the IMF's code, such as "PCOBA". The codes, the metrics and the proof of each unit are in
config/commodities.toml: the IMF's own labels are wrong or silent for some (cobalt "per pound" is per tonne).
Metrics: price_month_usd_per_<unit>, the average of the month, in US dollars.

observed_date: the month's last day.

available_date: 60 days after the month's end. The IMF gives no calendar. FRED, which copies each release, lists them
from June 2019 to December 2026: usually one to five weeks after the month, at worst 57 days (May 2022). One
hole is longer, July 2025 to January 2026, when the IMF itself went on publishing but FRED did not copy. The newest
month is therefore stored with an available_date that can still lie ahead.

Limit: the IMF corrects recent months without notice, and what we first load is the latest version.
"""

import xml.etree.ElementTree as ET
from calendar import monthrange
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

from pipeline.config import price_metrics
from pipeline.connectors import Observation
from pipeline.connectors._http import get

URL = "https://api.imf.org/external/sdmx/2.1/data/IMF.RES,PCPS/G001.{}.USD.M"  # G001 is the world
LAG = timedelta(days=60)
STALE_AFTER = timedelta(days=100)  # the longest wait seen, and the month being averaged


def parts() -> list[str]:
    return list(price_metrics("imf_prices"))


def fetch(start: date, end: date, part: str) -> Iterator[Observation]:
    # The whole series since 2019 is small, and shows whether the source still moves.
    observations = parse(get(URL.format(part), {"startPeriod": f"{min(start.year, 2019)}-01"}, pause=1), part)
    if observations[-1].observed_date < datetime.now(UTC).date() - STALE_AFTER:
        raise ValueError(f"{part}: IMF prices stop at {observations[-1].observed_date}")
    yield from (o for o in observations if start <= o.observed_date <= end)


def parse(body: bytes, code: str) -> list[Observation]:
    series = [element for element in ET.fromstring(body).iter() if element.tag.endswith("Series")]
    # SCALE is a power of ten to multiply with. It has always been 0.
    found = [[s.get(key) for key in ("INDICATOR", "DATA_TRANSFORMATION", "FREQUENCY", "SCALE")] for s in series]
    if found != [[code, "USD", "M", "0"]]:
        raise ValueError(f"{code}: unexpected IMF answer: {found!r:.300}")
    metric = price_metrics("imf_prices")[code]
    observations = []
    for row in series[0]:
        if row.get("OBS_VALUE") not in (None, "", "NaN"):
            year, month = map(int, row.get("TIME_PERIOD").split("-M"))
            day = date(year, month, monthrange(year, month)[1])
            observations.append(Observation(metric, code, day, day + LAG, round(float(row.get("OBS_VALUE")), 4)))
    if not observations:
        raise ValueError(f"{code}: no prices")
    return sorted(observations, key=lambda o: o.observed_date)
