"""Monthly commodity prices from the World Bank's "Pink Sheet" spreadsheet, used for urea and potash.

Entity: the name of the column without its footnote marks, such as "Potassium chloride". Which columns, and the check
of each unit, are in config/commodities.toml. The unit must also match the one written under the column's name.
Metrics: price_month_usd_per_<unit>, the average of the month, in US dollars.

observed_date: the month's last day.

available_date: 15 days after the month's end. The sheet is updated in the first days of a month: "Updated on December
02, 2026" for November, and the Internet Archive has copies of the sheets of 2025 made on 4 May, 4 June, 5 August,
5 September, 4 October and 3 December. The one of January 2026, after the holidays, it copied on the 12th.

Limit: past months are corrected without notice, and what we first load is the latest version. A price can also change
its market: potash is Vancouver until 2019 and Brazil from 2020, urea is the Black Sea until February 2022 and the
Middle East since.
"""

import io
import re
import xml.etree.ElementTree as ET
import zipfile
from calendar import monthrange
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

from pipeline.config import price_metrics
from pipeline.connectors import Observation
from pipeline.connectors._http import get

PAGE = "https://www.worldbank.org/en/research/commodity-markets"  # the file's own address changes every year
LINK = re.compile(r"https://thedocs\.worldbank\.org/[\w/.-]+/CMO-Historical-Data-Monthly\.xlsx")
SHEET = "Monthly Prices"
UNITS = {"($/mt)": "tonne", "($/bbl)": "barrel", "($/mmbtu)": "mmbtu"}
LAG = timedelta(days=15)
STALE_AFTER = timedelta(days=75)  # a month, the lag, and a month without a release
MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RELATION = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def parts() -> list[str]:
    return list(price_metrics("world_bank_prices"))


def fetch(start: date, end: date, part: str) -> Iterator[Observation]:
    link = LINK.search(get(PAGE, pause=2).decode())
    if not link:
        raise ValueError(f"no link to the monthly prices on {PAGE}")
    observations = parse(get(link[0], pause=2), part)
    if observations[-1].observed_date < datetime.now(UTC).date() - STALE_AFTER:
        raise ValueError(f"{part}: World Bank prices stop at {observations[-1].observed_date}")
    yield from (o for o in observations if start <= o.observed_date <= end)


def parse(body: bytes, name: str) -> list[Observation]:
    rows = _rows(body)
    metric = price_metrics("world_bank_prices")[name]
    columns = [
        (column, UNITS.get(units.get(column)))
        for titles, units in zip(rows, rows[1:])
        for column, title in titles.items()
        if title.rstrip(" *") == name
    ]
    if len(columns) != 1 or not metric.endswith(f"_usd_per_{columns[0][1]}"):
        raise ValueError(f"{name}: expected one column for {metric}, found {columns}")
    observations = []
    for row in rows:
        month = re.fullmatch(r"(\d{4})M(\d\d)", row.get("A", ""))
        value = row.get(columns[0][0], "")
        if month and value.strip(".… "):  # dots mean no price
            year, number = map(int, month.groups())
            day = date(year, number, monthrange(year, number)[1])
            observations.append(Observation(metric, name, day, day + LAG, float(value)))
    if not observations:
        raise ValueError(f"{name}: no prices")
    return observations


def _rows(body: bytes) -> list[dict[str, str]]:
    """The price sheet as one {column letter: text} per row. It is found by name: the file has a hidden sheet before it."""
    with zipfile.ZipFile(io.BytesIO(body)) as book:
        def read(name):
            return ET.fromstring(book.read(f"xl/{name}"))

        key = next(sheet.get(RELATION) for sheet in read("workbook.xml").iter(MAIN + "sheet") if sheet.get("name") == SHEET)
        target = next(link.get("Target") for link in read("_rels/workbook.xml.rels") if link.get("Id") == key)
        strings = ["".join(t.text or "" for t in item.iter(MAIN + "t")) for item in read("sharedStrings.xml")]
        rows = []
        for row in read(target).iter(MAIN + "row"):
            rows.append({})
            for cell in row:
                value = cell.findtext(MAIN + "v")
                if value is not None:
                    rows[-1][cell.get("r").rstrip("0123456789")] = strings[int(value)] if cell.get("t") == "s" else value
    return rows
