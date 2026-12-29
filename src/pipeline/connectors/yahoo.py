"""Daily prices from Yahoo Finance, for every configured ticker and SPY (the S&P 500 fund).

The endpoint is unofficial: it can change or stop without notice.

Entity: the ticker. Metrics:
    close_usd        closing price as it was traded that day
    volume_shares    shares traded that day
    adj_close_usd    the same price with dividends reinvested and splits undone, for returns

Use adj_close_usd for returns: the total return from day A to day B is
adj_close_usd(B) / adj_close_usd(A) - 1. Use close_usd only for the price itself.

Why these are not Yahoo's own columns. Yahoo restates its history backwards: at every split
it rescales all earlier prices, and at every dividend all earlier adjusted prices. Stored
as they are, each dividend would add a "revised" version of every earlier day, thousands of
rows that say nothing new, and a 2019 price would depend on events years later. So:
  - close_usd and volume_shares have later splits taken out again, giving the prices people
    saw. AMZN closed at 2447.00 on 3 June 2022, not at the 122.35 Yahoo shows since its
    20-for-1 split. A split therefore makes close_usd jump.
  - adj_close_usd runs forwards from ANCHOR, where it equals close_usd, and grows with each
    dividend and split, so a new dividend changes only the days from then on. Dividends are
    reinvested at the ex-date's close: that day's return is (close + dividend) / previous
    close - 1. Yahoo assumes a slightly lower price that nobody traded at. That matters only
    for very large dividends: ZIM on 4 April 2023 returned 10.5%, not Yahoo's 14.5%.
A FedEx-style spin-off is a split in Yahoo's data (1241:1000 on 1 June 2026) and handled so.

This needs every split up to today and every dividend since ANCHOR, so each run makes one
request for the full history, whatever the range, and then yields only the range.

available_date: the same day. The close is public at 16:00 New York time, too late to trade
at that price: act on the next day. Today is always skipped, even after the close, because
volume is still being counted.
"""

import json
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from urllib.parse import quote
from zoneinfo import ZoneInfo

from pipeline.config import load_companies
from pipeline.connectors import Observation
from pipeline.connectors._http import get

BENCHMARK = "SPY"
ANCHOR = date(2019, 1, 1)  # moving this rescales every adj_close_usd and adds a version of each
LONGEST_GAP = timedelta(days=7)  # markets have not closed longer since 2001


def parts() -> list[str]:
    return [company.ticker for company in load_companies()] + [BENCHMARK]


def fetch(start: date, end: date, part: str) -> Iterator[Observation]:
    now = datetime.now(UTC)
    first = datetime.combine(min(start, ANCHOR), datetime.min.time(), UTC)
    body = get(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(part, safe='')}",
        {
            "period1": int(first.timestamp()),
            "period2": int(now.timestamp()),
            "interval": "1d",
            "events": "div,splits",
        },
        pause=1,
    )
    observations = parse(body, part, now)
    if now.date() - observations[-1].observed_date > LONGEST_GAP:
        raise ValueError(f"{part}: prices stop at {observations[-1].observed_date}")
    yield from (o for o in observations if start <= o.observed_date <= end)


def parse(body: bytes, ticker: str, now: datetime) -> list[Observation]:
    result = json.loads(body)["chart"]["result"][0]
    meta = result["meta"]
    if (meta["symbol"], meta["currency"], meta["dataGranularity"]) != (ticker, "USD", "1d"):
        raise ValueError(f"{ticker}: not daily US dollar prices: {meta!r:.300}")
    zone = ZoneInfo(meta["exchangeTimezoneName"])
    today = now.astimezone(zone).date()

    def day_of(timestamp: int) -> date:
        return datetime.fromtimestamp(timestamp, zone).date()

    events = result.get("events", {})
    splits = {day_of(s["date"]): s["numerator"] / s["denominator"] for s in events.get("splits", {}).values()}
    dividends = {day_of(d["date"]): d["amount"] for d in events.get("dividends", {}).values()}
    quotes = result["indicators"]["quote"][0]

    days: list[tuple[date, float, int, float]] = []  # day, close, volume, growth of one share since the first day
    growth = 1.0
    for timestamp, close, volume in zip(result["timestamp"], quotes["close"], quotes["volume"], strict=True):
        day = day_of(timestamp)
        if day >= today or close is None or volume is None:
            continue
        later_splits = _product(ratio for on, ratio in splits.items() if on > day)
        # shortcut: rounded to cents so a later split cannot add noise; revisit for penny stocks.
        close = round(close * later_splits, 2)
        if days:
            previous_day = days[-1][0]
            if not timedelta(0) < day - previous_day <= LONGEST_GAP:
                raise ValueError(f"{ticker}: prices jump from {previous_day} to {day}")
            # A range, not just `day`, so an event on a day without a price is not lost.
            ratio = _product(r for on, r in splits.items() if previous_day < on <= day)
            paid = sum(round(d * later_splits, 4) for on, d in dividends.items() if previous_day < on <= day)
            growth *= ratio * (1 + paid / close)
        days.append((day, close, round(volume / later_splits), growth))
    if not days:
        raise ValueError(f"{ticker}: no prices")

    # Growth on the anchor day, or on the first day of a company listed later.
    base = next(growth for day, _, _, growth in days if day >= ANCHOR)
    return [
        Observation(metric, ticker, day, day, value)
        for day, close, volume, growth in days
        for metric, value in (
            ("close_usd", close),
            ("volume_shares", volume),
            ("adj_close_usd", round(close * growth / base, 6)),
        )
    ]


def _product(ratios) -> float:
    total = 1.0
    for ratio in ratios:
        total *= ratio
    return total
