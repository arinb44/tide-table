"""Who buys which commodity from whom, per year, from UN Comtrade's free preview service.

Entity: "<exporter>><importer>" in ISO3 codes, such as "CHL>CHN", as the importer's customs reported it.
Metrics, for each commodity in config/commodities.toml, which also lists its customs codes and importers:
    imports_<commodity>_tonnes   net weight in metric tons
    imports_<commodity>_usd      value in US dollars as reported, usually with freight and insurance

observed_date: 31 December of the year.

available_date: the day after the UN's own date for the latest release of that importer's figures for that year. The UN
publishes each country when it reports: between two weeks and more than a year after the year's end, half of them after
160 days or more. Countries also send corrected years. Only the latest version can be downloaded, so its date is the
only honest one, even where a first version came out long before. A release that changes nothing adds a version with
the same value and a later date.

What is left out:
    - The world total (partner "World") is not a flow. It only checks that the partners add up to it.
    - Partners that are not a country, such as "areas not elsewhere specified", bunkers and free zones, and goods a
      country re-imports from itself. "Other Asia, not elsewhere specified" is kept as TWN: it is Taiwan's trade.
    - Tonnes, when the weight of any of the commodity's codes is missing for that pair. The value is still there.
Weights: where the net weight is empty and the second quantity is in kilograms, that is used. The UN estimates others
from values and usual prices: about a tenth of the tonnes of fuels and LNG in 2024, few elsewhere. Tonnes are the
weight of the goods as shipped, not of the metal in them. A tiny flow can carry an absurd weight.

The preview answers with 500 rows at most and does not say when it cut something off. So 500 rows count as cut off, and
the importers are then asked for in two halves. It takes one year per request, and about one request per second from
all of an address together: hence the pause.
"""

import json
import re
from collections import defaultdict
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache

from pipeline.config import load_commodities
from pipeline.connectors import Observation
from pipeline.connectors._http import get

SERVER = "https://comtradeapi.un.org/public/v1"
MAX_PARALLEL = 1
PAUSE = 4.5  # seconds
MOST_ROWS = 500
KILOGRAMS = 8  # the UN's code for the unit; 32 is kg of potassium oxide, which is something else
WORLD = "W00"
TAIWAN = "S19"
SLOWEST = 2  # years after which at least one importer must have reported


def parts() -> list[str]:
    return [commodity.id for commodity in load_commodities()]


def fetch(start: date, end: date, part: str) -> Iterator[Observation]:
    commodity = next(commodity for commodity in load_commodities() if commodity.id == part)
    today = datetime.now(UTC).date()
    releases = _releases(today)
    if unknown := set(commodity.importers) - {importer for _, importer in releases}:
        raise ValueError(f"{part}: UN Comtrade has no reports from {', '.join(sorted(unknown))}")
    for year in range(start.year, end.year + 1):
        if not start <= date(year, 12, 31) <= end:
            continue
        reported = {i: releases[year, i] for i in commodity.importers if (year, i) in releases}
        if not reported and year <= today.year - SLOWEST:
            raise ValueError(f"{part}: no importer has reported {year}")
        rows = _download(year, commodity.hs_codes, [code for code, _ in reported.values()]) if reported else []
        yield from observations(rows, part, year, {importer: day for importer, (_, day) in reported.items()})


@lru_cache(maxsize=1)  # one answer covers every commodity; `today` makes a worker that runs for days ask again
def _releases(today: date) -> dict[tuple[int, str], tuple[int, date]]:
    """(year, importer): the UN's number for the importer, and the first day its latest figures were surely public."""
    return {
        (row["period"], _iso3(row["reporterISO"])): (
            row["reporterCode"],
            datetime.fromisoformat(row["lastReleased"][:19]).date() + timedelta(days=1),  # its time zone is not stated
        )
        for row in _data(get(f"{SERVER}/getDA/C/A/HS", pause=PAUSE))
    }


def _download(year: int, hs_codes: list[str], reporters: list[int]) -> list[dict]:
    rows = _data(get(f"{SERVER}/preview/C/A/HS", {
        "period": year,
        "cmdCode": ",".join(hs_codes),
        "reporterCode": ",".join(map(str, reporters)),
        "flowCode": "M",
        "motCode": 0,  # all means of transport, all customs procedures, no second partner: totals only
        "customsCode": "C00",
        "partner2Code": 0,
        "includeDesc": "true",  # else the ISO3 codes are empty
    }, pause=PAUSE))
    if len(rows) < MOST_ROWS:
        return rows
    if len(reporters) == 1:
        raise ValueError(f"UN Comtrade cut off {hs_codes} of importer {reporters[0]} in {year}")
    half = len(reporters) // 2
    return _download(year, hs_codes, reporters[:half]) + _download(year, hs_codes, reporters[half:])


def observations(rows: list[dict], commodity: str, year: int, available: dict[str, date]) -> Iterator[Observation]:
    totals, sums = {}, defaultdict(float)
    flows: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in rows:
        importer, exporter = _iso3(row["reporterISO"]), _iso3(row["partnerISO"])
        if row["refYear"] != year or row["flowCode"] != "M" or importer not in available:
            raise ValueError(f"{commodity}: asked for imports in {year}, got {row!r:.300}")
        if exporter == WORLD:
            totals[importer, row["cmdCode"]] = row["primaryValue"]
            continue
        sums[importer, row["cmdCode"]] += row["primaryValue"]
        if exporter != importer and re.fullmatch("[A-Z]{3}", exporter):
            flows[exporter, importer].append(row)
    for key in totals.keys() | sums.keys():
        if abs(totals.get(key, 0) - sums[key]) > 0.01 * totals.get(key, 0) + 1:
            raise ValueError(f"{commodity} {year}: partners of {key} add up to {sums[key]:.0f}, not {totals.get(key)}")
    for (exporter, importer), parts_of_flow in flows.items():
        usd = sum(row["primaryValue"] for row in parts_of_flow)
        weights = [_kilograms(row) for row in parts_of_flow]
        for unit, value in (("usd", round(usd, 2)), ("tonnes", round(sum(weights) / 1000, 3) if all(weights) else 0)):
            if value:
                yield Observation(
                    f"imports_{commodity}_{unit}", f"{exporter}>{importer}", date(year, 12, 31), available[importer], value
                )


def _kilograms(row: dict) -> float:
    """0 if the weight is unknown. `qty` is never used: where netWgt is empty it can be an estimate five times too high."""
    return row["netWgt"] or (row["altQty"] if row["altQtyUnitCode"] == KILOGRAMS else 0) or 0


def _iso3(code: str) -> str:
    return "TWN" if code == TAIWAN else code


def _data(body: bytes) -> list[dict]:
    answer = json.loads(body)
    if answer.get("error") or answer["count"] != len(answer["data"]):
        raise ValueError(f"UN Comtrade: {answer!r:.300}")
    return answer["data"]
