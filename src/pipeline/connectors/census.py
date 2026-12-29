"""US online retail sales per quarter, from the Census Bureau's own spreadsheet.

Entity: "US". Metric: ecommerce_sales_quarter_sa_usd, in dollars (Census gives millions),
seasonally adjusted ("sa"), not adjusted for prices.

observed_date: the quarter's last day.

available_date: the quarter's end plus 55 days. Census press releases for 2019 to 2026 came
48 to 51 days after the quarter, except the three in LATE_RELEASES, held up by government
shutdowns. After another shutdown, add the real date there before loading that quarter.

Limit: Census revises earlier quarters with each release and the seasonal factors every
year. The spreadsheet has only the latest figures, so a revision made before our first load
cannot be seen: old quarters carry today's value under their original date.

Why not FRED, which carries the same series: it does not answer automated clients that give
their own name.
"""

import io
import re
import xml.etree.ElementTree as ET
import zipfile
from calendar import monthrange
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

from pipeline.connectors import Observation
from pipeline.connectors._http import get

URL = "https://www.census.gov/retail/mrts/www/data/excel/tsadjustedsales.xlsx"
LAG = timedelta(days=55)
STALE_AFTER = timedelta(days=200)  # a quarter, the lag, and a long shutdown
LATE_RELEASES = {  # quarter end: date on the Census press release
    date(2018, 12, 31): date(2019, 3, 13),
    date(2025, 9, 30): date(2025, 12, 18),
    date(2025, 12, 31): date(2026, 3, 10),
}
QUARTER = re.compile(r"([1-4])(?:st|nd|rd|th) quarter (\d{4})")
XML = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def fetch(start: date, end: date) -> Iterator[Observation]:
    observations = parse(get(URL, pause=3))  # robots.txt asks for 3 seconds
    newest = max(o.observed_date for o in observations)
    if newest < datetime.now(UTC).date() - STALE_AFTER:
        raise ValueError(f"Census figures stop at {newest}")
    yield from (o for o in observations if start <= o.observed_date <= end)


def parse(body: bytes) -> list[Observation]:
    rows = _cells(body)
    titles = " ".join(rows.get(1, {}).values())
    if "(Adjusted" not in titles or rows.get(8, {}).get("D", "").strip() != "E-commerce":
        raise ValueError(f"unexpected Census spreadsheet: {titles!r:.200}")
    sales = {}
    for row in rows.values():
        if match := QUARTER.match(row.get("B", "").strip()):
            quarter, year = map(int, match.groups())
            sales[date(year, quarter * 3, monthrange(year, quarter * 3)[1])] = float(row["D"]) * 1e6
    ends = sorted(sales)
    if not ends or any(not 89 <= (b - a).days <= 93 for a, b in zip(ends, ends[1:])):
        raise ValueError("Census spreadsheet: no quarters, or one is missing")
    return [
        Observation("ecommerce_sales_quarter_sa_usd", "US", day, LATE_RELEASES.get(day, day + LAG), sales[day])
        for day in ends
    ]


def _cells(body: bytes) -> dict[int, dict[str, str]]:
    """The first sheet as {row number: {column letter: text}}. An .xlsx file is zipped XML."""
    with zipfile.ZipFile(io.BytesIO(body)) as book:
        strings = ["".join(t.text or "" for t in item.iter(XML + "t")) for item in ET.fromstring(book.read("xl/sharedStrings.xml"))]
        sheet = ET.fromstring(book.read("xl/worksheets/sheet1.xml"))
    rows: dict[int, dict[str, str]] = {}
    for cell in sheet.iter(XML + "c"):
        value = cell.findtext(XML + "v")
        if value is not None:
            column, row = re.fullmatch(r"([A-Z]+)(\d+)", cell.get("r")).groups()
            rows.setdefault(int(row), {})[column] = strings[int(value)] if cell.get("t") == "s" else value
    return rows
