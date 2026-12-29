"""News reports of military force around the world, from GDELT, into table `conflict_events`.

    uv run pipeline conflicts

Source: The GDELT Project (gdeltproject.org). Show this line wherever the data is shown.

These are news REPORTS, not confirmed events: GDELT's computers read the articles and make
mistakes. On 7 December 2026 reports of attacks in Japan rose sixfold, because newspapers
remembered Pearl Harbor. Every label must say "news reports".

One zip file per day since 1 January 2026, of 3 to 9 MB. The first load is about 360 files, 2 GB
and 10 minutes, and leaves roughly 150,000 rows (35 MB). It can be stopped at any time: each day is saved
whole, and the next run asks only for the days that are missing.

What is kept, about 1 row in 60:
  - CAMEO codes for military force: 190 (unspecified), 191 (blockade), 193 (small arms), 194
    (artillery and tanks), 195, 1951, 1952 (from the air) and 196 (broken ceasefire).
  - Only if a military takes part, or the two sides belong to different countries. The same
    codes are used for crime. This cuts the United States from about 1,800 rows a day to 200,
    and makes strikes stand out more: Cuba on 28 December 2026 had 60 times its usual reports.
  - In the United States, only if another country acts against it, and never in Washington.
    Strikes abroad are announced there and in New York, and GDELT then puts them there: without
    this rule Norfolk came out as "high" when the Iran war began.
  - Only if it describes the last 7 days: older ones are mostly anniversaries.
Rows with the same day, code and point are joined into one.

first_public: the day after the file's day. The files appear at 7:00 UTC on that day. If a later
file repeats an event, the row keeps the numbers of the first file, so a row never says more than
was known on first_public.

Not an ordinary connector (the name starts with "_"), because an event with a point on the map
is not a number per day, so `pipeline ingest` does not run it.
"""

import io
import zipfile
from datetime import UTC, date, datetime, timedelta
from urllib.error import HTTPError

import psycopg

from pipeline.connectors._http import get
from pipeline.db import connect

URL = "https://data.gdeltproject.org/events/{:%Y%m%d}.export.CSV.zip"
ATTRIBUTION = "Source: The GDELT Project (gdeltproject.org). News reports, not confirmed events."
FIRST_DAY = date(2026, 1, 1)
PAUSE = 1  # seconds before every file
FEWEST = 10_000  # rows in a file; the quietest day looked at had 52,760, so fewer means a broken one
CODES = {"190", "191", "193", "194", "195", "1951", "1952", "196"}
OLDEST = 7  # days between an event and the file that reports it
# Columns of a GDELT 1.0 file, counted from 0.
COLUMNS = 58
DAY, CODE, MENTIONS, PRECISION, PLACE, COUNTRY, REGION, LAT, LON, SOURCE = 1, 26, 31, 49, 50, 51, 52, 53, 54, 57
WHOLE_COUNTRY = "1"  # a PRECISION: about a third of the reports kept name no place inside the country
ACTOR_COUNTRIES = 7, 17
ACTOR_TYPES = 12, 13, 14, 22, 23, 24


def main() -> None:
    broken = []
    with connect() as conn:
        done = {day for (day,) in conn.execute("SELECT day FROM conflict_days")}
        days = (datetime.now(UTC).date() - FIRST_DAY).days  # today's file comes out tomorrow
        for day in (FIRST_DAY + timedelta(days=n) for n in range(days)):
            if day in done:
                continue
            try:
                events = parse(get(URL.format(day), pause=PAUSE), day)
            except HTTPError as error:
                if error.code != 404:
                    raise
                print(f"conflicts {day}: not published")
            except (ValueError, zipfile.BadZipFile) as error:  # one bad file must not block the days after it
                broken.append(day)
                print(f"conflicts {day}: {error}")
            else:
                save(conn, day, events)
                print(f"conflicts {day}: {len(events)} places with reports", flush=True)
    if broken:
        raise SystemExit(f"conflicts: {len(broken)} days could not be read; the next run tries them again")


def parse(body: bytes, file_day: date) -> list[tuple]:
    """The rows for conflict_events in one daily file."""
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        lines = archive.read(archive.namelist()[0]).decode("utf-8", "replace").rstrip("\n").split("\n")
    if len(lines) < FEWEST:
        raise ValueError(f"GDELT's file has {len(lines)} rows, expected at least {FEWEST}")
    found: dict[tuple, dict[str, int]] = {}  # event -> {source: mentions}
    places: dict[tuple, str] = {}
    for line in lines:
        row = line.split("\t")
        if len(row) != COLUMNS:
            raise ValueError(f"GDELT's file has a row of {len(row)} columns, expected {COLUMNS}")
        if row[CODE] not in CODES or not row[LAT] or not row[LON] or not _military(row):
            continue
        day = datetime.strptime(row[DAY], "%Y%m%d").date()
        if 0 <= (file_day - day).days <= OLDEST:
            event = day, row[CODE], float(row[LAT]), float(row[LON]), row[COUNTRY], row[PRECISION] == WHOLE_COUNTRY
            sources = found.setdefault(event, {})
            places.setdefault(event, row[PLACE])
            sources[row[SOURCE]] = sources.get(row[SOURCE], 0) + int(row[MENTIONS])
    public = file_day + timedelta(days=1)
    return [
        (*event, places[event], public, len(sources), sum(sources.values()), _link(max(sources, key=sources.get)))
        for event, sources in found.items()
    ]


def save(conn: psycopg.Connection, file_day: date, events: list[tuple]) -> None:
    """Store one file. The order in which files are loaded makes no difference."""
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO conflict_events (day, code, lat, lon, country, whole_country, place, first_public, reports, mentions, url)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (day, code, lat, lon, country, whole_country) DO UPDATE SET
                (place, first_public, reports, mentions, url)
                = (excluded.place, excluded.first_public, excluded.reports, excluded.mentions, excluded.url)
            WHERE excluded.first_public < conflict_events.first_public
            """,
            sorted(events, key=lambda event: event[:6]),  # two runs at once then lock rows in the same order
        )
        cur.execute("INSERT INTO conflict_days (day) VALUES (%s) ON CONFLICT DO NOTHING", [file_day])


def _military(row: list[str]) -> bool:
    one, other = (row[column] for column in ACTOR_COUNTRIES)
    if row[COUNTRY] == "US":
        return one not in ("", "USA") and other == "USA" and row[REGION] != "USDC"
    return any(row[column] == "MIL" for column in ACTOR_TYPES) or bool(one and other and one != other)


def _link(source: str) -> str | None:
    return source if source.startswith(("http://", "https://")) else None


if __name__ == "__main__":
    main()
