"""Ships calling at 45 ports per day, and the cargo they moved, from IMF PortWatch.

Sources: Kpler; UN Global Platform; IMF PortWatch (portwatch.imf.org). Show this line
wherever the data is shown (portwatch.ATTRIBUTION).

Entity: PortWatch's port id, such as "port664", because port names repeat. Names, countries
and the reason for following each port are in config/ports.toml.
Metrics, per type of ship:
    port_calls_<type>       ships that arrived at berth that day (UTC)
    imports_<type>_tonnes   estimated cargo unloaded, in metric tons
    exports_<type>_tonnes   estimated cargo loaded, in metric tons
Types: container, dry_bulk, general_cargo, roro, tanker, non_tanker (the first four
together) and total. Ship counts are the sturdier of the two: tonnes are modelled from each
ship's size and draught, and are net: loading and unloading in one call cannot be told apart.
The IMF advises 7- or 14-day averages, and changes rather than levels.

The IMF announced in December 2026 that updates pause from early 2027 while it changes its
ship-data provider. Jobs then fail with "no rows from ...": that is the source, not a bug.

available_date: the day plus 11, but never before the IMF first published that series.
  - The IMF publishes on Tuesdays at 9:00 New York time. For ports the release of Tuesday
    22 December 2026 ended on Friday the 18th, two days before the chokepoints' did. So a
    Friday is published after 4 days and a Saturday after 10. One day is added for a late
    release. That is why the lag is longer than the 9 days in portwatch.py.
  - PortWatch opened on 15 November 2023 and has added ports since. See _public_since.
So a strict backtest starts in late 2023. To explore the longer history anyway, use
observed_date + 11 and call the result exploratory.

A limit to remember in a backtest: the IMF revises the whole history when it adds vessels or
redraws a port's boundary, often several times a year. What we first load is the latest
version. Changes after our first load are kept as new versions.

The IMF's terms ask for permission before automated bulk downloads. So this follows a chosen
few ports, one request at a time, and `ingest` asks again only for recent days.
The server also counts work: 6,000 units a minute, where one port's whole history cost roughly
1,300 in December 2026. Hence 15 seconds between requests, about 12 minutes for all ports.
The service is down on Tuesdays from 6 to 9 AM New York time.
"""

from collections.abc import Iterator
from datetime import date, timedelta

from pipeline.config import load_ports
from pipeline.connectors import Observation
from pipeline.connectors.portwatch import SERVER, complete_days, daily_query, download

URL = f"{SERVER}/Daily_Ports_Data/FeatureServer/0/query"
MAX_PARALLEL = 1
PAUSE = 15  # seconds before every request, so whole histories stay under the server's quota
LAG = timedelta(days=11)
LATEST = timedelta(days=18)  # data older than this must be there: the lag plus one missed week

SHIPS = {  # their name: ours
    "_container": "container",
    "_dry_bulk": "dry_bulk",
    "_general_cargo": "general_cargo",
    "_roro": "roro",
    "_tanker": "tanker",
    "_cargo": "non_tanker",
    "": "total",
}
METRICS = {  # their column: our metric
    **{f"portcalls{theirs}": f"port_calls_{ours}" for theirs, ours in SHIPS.items()},
    **{f"import{theirs}": f"imports_{ours}_tonnes" for theirs, ours in SHIPS.items()},
    **{f"export{theirs}": f"exports_{ours}_tonnes" for theirs, ours in SHIPS.items()},
}
SHIP_TYPES_OF_2024 = ("container", "dry_bulk", "general_cargo", "roro")


def parts() -> list[str]:
    return [port.id for port in load_ports()]


def fetch(start: date, end: date, part: str) -> Iterator[Observation]:
    name = next(port.name for port in load_ports() if port.id == part)
    query = daily_query(part, start, end, ["portid", "portname", *METRICS])
    query["maxRecordCountFactor"] = 5  # else 1,000 rows at most, so three requests for one history
    rows = download(URL, query, pause=PAUSE)
    yield from observations(rows, start, end, part, name)


def observations(rows: list[dict], start: date, end: date, port_id: str, name: str) -> Iterator[Observation]:
    for day, row in complete_days(rows, start, end, name, LATEST):
        if row["portid"] != port_id:  # two ports can share a name
            raise ValueError(f"asked for {port_id}, got {row['portid']}")
        for column, metric in METRICS.items():
            if row[column] is not None:
                available = max(day + LAG, _public_since(port_id, metric))
                yield Observation(metric, port_id, day, available, row[column])


def _public_since(port_id: str, metric: str) -> date:
    """From the change log on portwatch.imf.org/pages/data-and-methodology. It names the ids
    added in each year or month, so those count from that period's last day. Ids 2427 to
    2429 are not in the log and count as the next batch. The split of cargo ships into
    four types came in 2024."""
    number = int(port_id.removeprefix("port"))
    for first_id, added in (
        (2509, date(2026, 11, 30)),
        (2477, date(2026, 4, 30)),
        (2427, date(2026, 2, 28)),
        (2289, date(2025, 12, 31)),
        (2001, date(2024, 12, 31)),
    ):
        if number >= first_id:
            return added
    if any(ship in metric for ship in SHIP_TYPES_OF_2024):
        return date(2024, 12, 31)
    return date(2023, 11, 15)
