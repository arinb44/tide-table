"""Events that disturbed ports or chokepoints, from IMF PortWatch, into table `disruptions`.

    uv run pipeline disruptions

Sources: Global Disaster Alert and Coordination System (GDACS); IMF PortWatch
(portwatch.imf.org). Show this line wherever the data is shown.

About 130 events since 2019, in one request: red-alert natural disasters, and a few others
such as the Red Sea attacks, the Panama Canal drought and the US port strike. The IMF lists
the affected places. It adds events now and then, not on a schedule.

Context only, never a trading signal. The dates do not show when an event became known here:
  - Everything before September 2023 was entered at once, before PortWatch opened.
  - Later events were often entered weeks or months after they happened.
  - The edit date is not kept up. The Panama Canal event was last "edited" in February 2024
    but ends in August 2024, so its end was changed without a trace.
From now on, first_seen shows when we first saw an event. Its other columns are overwritten
when the IMF changes them.

Not an ordinary connector (the name starts with "_"), because an event with a name and a list
of places is not a number per day, so `pipeline ingest` does not run it.
"""

from datetime import UTC, date, datetime

import psycopg

from pipeline.connectors.portwatch import CHOKEPOINTS, SERVER, download
from pipeline.db import connect

URL = f"{SERVER}/portwatch_disruptions_database/FeatureServer/0/query"
ATTRIBUTION = "Sources: Global Disaster Alert and Coordination System (GDACS); IMF PortWatch (portwatch.imf.org)"
FEWEST = 132  # events on 27 December 2026; the list only grows, so fewer means an incomplete answer
COLUMNS = ["eventid", "eventtype", "htmlname", "alertlevel", "fromdate", "todate", "editdate", "affectedports"]
KINDS = {  # GDACS codes
    "DR": "drought",
    "EQ": "earthquake",
    "FL": "flood",
    "OT": "other",
    "TC": "tropical cyclone",
    "TS": "tsunami",
    "VO": "volcanic eruption",
    "WF": "forest fire",
}
CHOKEPOINT_NAMES = {place_id: name for name, place_id in CHOKEPOINTS.items()}


def main() -> None:
    query = {"where": "1=1", "outFields": ",".join(COLUMNS), "orderByFields": "eventid", "returnGeometry": "false", "f": "json"}
    events = parse(download(URL, query, pause=2))
    with connect() as conn:
        save(conn, events)
    print(f"disruptions: {len(events)} events")


def parse(rows: list[dict]) -> list[tuple]:
    if len(rows) < FEWEST:
        raise ValueError(f"PortWatch sent {len(rows)} events, expected at least {FEWEST}")
    return [
        (
            row["eventid"],
            KINDS[row["eventtype"]],
            " ".join(row["htmlname"].split()),
            row["alertlevel"],
            _day(row["fromdate"]),
            _day(row["todate"]) if row["todate"] is not None else None,
            [CHOKEPOINT_NAMES.get(place, place) for place in (row["affectedports"] or "").replace(";", " ").split()],
            _day(row["editdate"]),
        )
        for row in rows
    ]


def save(conn: psycopg.Connection, events: list[tuple]) -> None:
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO disruptions (event_id, kind, name, alert, start_date, end_date, places, edited_on)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (event_id) DO UPDATE SET
                (kind, name, alert, start_date, end_date, places, edited_on)
                = (excluded.kind, excluded.name, excluded.alert, excluded.start_date, excluded.end_date,
                   excluded.places, excluded.edited_on)
            """,
            events,
        )


def _day(milliseconds: int) -> date:
    return datetime.fromtimestamp(milliseconds / 1000, UTC).date()


if __name__ == "__main__":
    main()
