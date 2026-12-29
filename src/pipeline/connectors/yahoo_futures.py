"""Daily futures prices of commodities from Yahoo Finance: oil, diesel, US natural gas and copper.

The endpoint is unofficial, as in yahoo.py: it can change or stop without notice.

Entity: Yahoo's symbol, such as "HG=F". The symbols and the check of each unit are in config/commodities.toml.
Metrics: futures_close_usd_per_<unit>, the last price of the day.

"=F" is always the contract that ends next. When it ends, the series moves to the following one, so a jump at the end
of a month can be the change of contract and not of the market. Do not compute returns across it. A price can be below
zero: CL=F closed at -37.63 on 20 April 2020.

available_date: the next day. Trading goes on until 17:00 New York time, and today is always skipped because its price
still moves.
"""

import json
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from urllib.parse import quote
from zoneinfo import ZoneInfo

from pipeline.config import price_metrics
from pipeline.connectors import Observation
from pipeline.connectors._http import get

LAG = timedelta(days=1)
LONGEST_GAP = timedelta(days=7)  # a longer hole is a fault, not a holiday


def parts() -> list[str]:
    return list(price_metrics("yahoo_futures"))


def fetch(start: date, end: date, part: str) -> Iterator[Observation]:
    now = datetime.now(UTC)
    # At least the last weeks, so that a symbol that stopped is noticed whatever the range.
    first = datetime.combine(min(start, now.date() - 4 * LONGEST_GAP), datetime.min.time(), UTC)
    body = get(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(part, safe='')}",
        {"period1": int(first.timestamp()), "period2": int(now.timestamp()), "interval": "1d"},
        pause=1,
    )
    observations = parse(body, part, now)
    if now.date() - observations[-1].observed_date > LONGEST_GAP:
        raise ValueError(f"{part}: prices stop at {observations[-1].observed_date}")
    yield from (o for o in observations if start <= o.observed_date <= end)


def parse(body: bytes, symbol: str, now: datetime) -> list[Observation]:
    result = json.loads(body)["chart"]["result"][0]
    meta = result["meta"]
    if (meta["symbol"], meta["currency"], meta["dataGranularity"]) != (symbol, "USD", "1d"):
        raise ValueError(f"{symbol}: not daily US dollar prices: {meta!r:.300}")
    zone = ZoneInfo(meta["exchangeTimezoneName"])
    metric = price_metrics("yahoo_futures")[symbol]
    observations = []
    for timestamp, close in zip(result["timestamp"], result["indicators"]["quote"][0]["close"], strict=True):
        day = datetime.fromtimestamp(timestamp, zone).date()
        if day >= now.astimezone(zone).date() or close is None:
            continue
        if observations and not timedelta(0) < day - observations[-1].observed_date <= LONGEST_GAP:
            raise ValueError(f"{symbol}: prices jump from {observations[-1].observed_date} to {day}")
        observations.append(Observation(metric, symbol, day, day + LAG, round(close, 4)))
    if not observations:
        raise ValueError(f"{symbol}: no prices")
    return observations
