"""Ships passing 28 maritime chokepoints per day, from IMF PortWatch.

Sources: Kpler; UN Global Platform; IMF PortWatch (portwatch.imf.org). Show this line
wherever the data is shown.

Entity: the chokepoint's name, such as "Suez Canal". Metrics, per type of ship:
    transits_<type>               ships that passed that day (UTC)
    trade_volume_<type>_tonnes    estimated cargo they carried, in metric tons
Types: container, dry_bulk, general_cargo, roro, tanker, non_tanker (the first four
together) and total. Ship counts are the sturdier of the two: tonnes are modelled from
each ship's size and draught.

available_date: the day plus 9, but never before the IMF first published that series (see
_public_since). So a strict backtest starts in late 2023. To explore the longer history
anyway, use observed_date + 9 and call the result exploratory. The IMF publishes on Tuesdays at 9:00 New York time, up to
and including the Sunday before. So a Sunday is published after 2 days and a Monday after 8. One
day is added for a late release. A fixed lag is never too early in a normal week.

The IMF announced in December 2026 that updates pause from early 2027 while it changes its
ship-data provider. Jobs then fail with "no rows from ...": that is the source, not a bug.

A limit to remember in a backtest:
  - The IMF revises the whole history when it adds vessels or redraws a boundary, often
    several times a year. What we first load is the latest version, not the one published
    at the time. Changes after our first load are kept as new versions.
"""

import json
import logging
import re
import time
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

from pipeline.connectors import Observation
from pipeline.connectors._http import get

ATTRIBUTION = "Sources: Kpler; UN Global Platform; IMF PortWatch (portwatch.imf.org)"
log = logging.getLogger(__name__)
SERVER = "https://services9.arcgis.com/weJ1QsnbMYJlCHdG/ArcGIS/rest/services"
URL = f"{SERVER}/Daily_Chokepoints_Data/FeatureServer/0/query"
FIRST_DAY = date(2019, 1, 1)
LAG = timedelta(days=9)
MAX_PARALLEL = 1
PAUSE = 10  # seconds before every request: a whole history costs roughly 900 of the 6,000 units a minute
PATIENCE = 15 * 60  # seconds to keep waiting while the server is over its quota
LATEST = timedelta(days=16)  # data older than this must be there: the lag plus one missed week
PAGE_ROWS = 4000  # one place's history fits in one page until 2029, then paging takes over

CHOKEPOINTS = {
    "Suez Canal": "chokepoint1",
    "Panama Canal": "chokepoint2",
    "Bosporus Strait": "chokepoint3",
    "Bab el-Mandeb Strait": "chokepoint4",
    "Malacca Strait": "chokepoint5",
    "Strait of Hormuz": "chokepoint6",
    "Cape of Good Hope": "chokepoint7",
    "Gibraltar Strait": "chokepoint8",
    "Dover Strait": "chokepoint9",
    "Oresund Strait": "chokepoint10",
    "Taiwan Strait": "chokepoint11",
    "Korea Strait": "chokepoint12",
    "Tsugaru Strait": "chokepoint13",
    "Luzon Strait": "chokepoint14",
    "Lombok Strait": "chokepoint15",
    "Ombai Strait": "chokepoint16",
    "Bohai Strait": "chokepoint17",
    "Torres Strait": "chokepoint18",
    "Sunda Strait": "chokepoint19",
    "Makassar Strait": "chokepoint20",
    "Magellan Strait": "chokepoint21",
    "Yucatan Channel": "chokepoint22",
    "Windward Passage": "chokepoint23",
    "Mona Passage": "chokepoint24",
    "Balabac Strait": "chokepoint25",
    "Bering Strait": "chokepoint26",
    "Mindoro Strait": "chokepoint27",
    "Kerch Strait": "chokepoint28",
}

METRICS = {  # their column: our metric
    "n_container": "transits_container",
    "n_dry_bulk": "transits_dry_bulk",
    "n_general_cargo": "transits_general_cargo",
    "n_roro": "transits_roro",
    "n_tanker": "transits_tanker",
    "n_cargo": "transits_non_tanker",
    "n_total": "transits_total",
    "capacity_container": "trade_volume_container_tonnes",
    "capacity_dry_bulk": "trade_volume_dry_bulk_tonnes",
    "capacity_general_cargo": "trade_volume_general_cargo_tonnes",
    "capacity_roro": "trade_volume_roro_tonnes",
    "capacity_tanker": "trade_volume_tanker_tonnes",
    "capacity_cargo": "trade_volume_non_tanker_tonnes",
    "capacity": "trade_volume_total_tonnes",
}


def parts() -> list[str]:
    return list(CHOKEPOINTS)


def fetch(start: date, end: date, part: str) -> Iterator[Observation]:
    rows = download(URL, _query(start, end, part), pause=PAUSE)
    yield from observations(rows, start, end, part)


class OverQuota(ValueError):
    """The server did too much work in the last minute, for us or for others, and asks to wait."""

    def __init__(self, message: str):
        super().__init__(message)
        asked = re.search(r"Retry after (\d+) sec", message)
        self.wait = int(asked[1]) + 5 if asked else 65


_refused_since: float | None = None  # when the server began to refuse this process, None if it answers


def download(url: str, query: dict, *, pause: float) -> list[dict]:
    """Every row of a query, page by page. Waits as long as the server asks when it is over its quota.

    After PATIENCE without one answer, this process stops asking for as long again and every job
    fails at once. Otherwise each of 68 jobs would start its own long wait at a server that is busy.
    """
    global _refused_since
    rows, more = [], True
    while more:
        if _refused_since and PATIENCE < time.monotonic() - _refused_since < 2 * PATIENCE:
            raise OverQuota("PortWatch stayed over its quota, so it was not asked again. Try `ingest` later")
        try:
            page, more = parse_page(get(url, {**query, "resultOffset": len(rows)}, pause=pause))
        except OverQuota as refusal:
            now = time.monotonic()
            if _refused_since is None or now - _refused_since >= 2 * PATIENCE:
                _refused_since = now
            log.info("PortWatch is over its quota, asking again in %s s", refusal.wait)
            time.sleep(refusal.wait)
        else:
            _refused_since = None
            rows += page
    return rows


def _public_since(name: str, metric: str) -> date:
    """PortWatch opened on 15 November 2023. Its change log gives later additions only by
    year (more chokepoints and ship types in 2024, the last four chokepoints in 2025), so
    those count from the year's last day."""
    number = int(CHOKEPOINTS[name].removeprefix("chokepoint"))
    if number >= 25:
        return date(2025, 12, 31)
    if number >= 13 or any(ship in metric for ship in ("container", "dry_bulk", "general_cargo", "roro")):
        return date(2024, 12, 31)
    return date(2023, 11, 15)


def _query(start: date, end: date, name: str) -> dict:
    return daily_query(CHOKEPOINTS[name], start, end, ["portname", *METRICS])


def daily_query(place_id: str, start: date, end: date, columns: list[str]) -> dict:
    return {
        "where": f"portid='{place_id}' AND date>=DATE '{start}' AND date<=DATE '{end}'",
        "outFields": ",".join(["date", *columns]),
        "orderByFields": "date",
        "resultRecordCount": PAGE_ROWS,
        "f": "json",
    }


def parse_page(body: bytes) -> tuple[list[dict], bool]:
    """The rows of one page, and whether another page follows."""
    data = json.loads(body)
    if error := data.get("error"):  # ArcGIS reports errors with HTTP status 200, so _http.get cannot see them
        kind = OverQuota if error.get("code") == 429 else ValueError
        raise kind(f"PortWatch error: {error!r:.300}")
    rows = [feature["attributes"] for feature in data["features"]]
    more = data.get("exceededTransferLimit", False)
    if more and not rows:
        raise ValueError("PortWatch promised more rows but sent none")
    return rows, more


def observations(rows: list[dict], start: date, end: date, name: str) -> Iterator[Observation]:
    for day, row in complete_days(rows, start, end, name, LATEST):
        for column, metric in METRICS.items():
            if row[column] is not None:
                available = max(day + LAG, _public_since(name, metric))
                yield Observation(metric, name, day, available, row[column])


def complete_days(rows: list[dict], start: date, end: date, name: str, latest: timedelta) -> Iterator[tuple[date, dict]]:
    """Each row with its day. Raises on another place's row, a hole, or a missing recent end."""
    expected = max(start, FIRST_DAY)
    for row in rows:
        day = date.fromisoformat(row["date"])
        # Every place has a row for every day, so a hole means the answer is incomplete.
        if day != expected or row["portname"] != name:
            raise ValueError(f"expected {name} on {expected}, got {row['portname']} on {day}")
        expected += timedelta(days=1)
        yield day, row
    if expected <= min(end, datetime.now(UTC).date() - latest):
        raise ValueError(f"{name}: no rows from {expected}, asked for up to {end}")
