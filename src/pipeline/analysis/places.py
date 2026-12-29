"""Which ports and chokepoints a company depends on, and which days of their data to leave out."""

import tomllib
from datetime import date

import pandas as pd

from pipeline.config import DataWarning, load_links, load_ports, load_warnings
from pipeline.connectors.portwatch import CHOKEPOINTS
from pipeline.db import ROOT

# PortWatch splits these harbours in two. Their ships are added up, whichever half a link names.
HARBOURS = {
    "port1188": "Shanghai",
    "port2027": "Shanghai",
    "port826": "Virginia (Norfolk)",
    "port2066": "Virginia (Norfolk)",
}
MALACCA_STEP = pd.Timestamp("2021-12-01")  # more receivers during November 2021 raised the counts for good
# The IMF filled in missing signals for "several areas in southeast Asia" without naming them,
# so all of the region's ports are treated as affected.
GAP = pd.Timestamp("2024-03-01"), pd.Timestamp("2024-07-31")
GAP_COUNTRIES = {"Vietnam", "Indonesia", "Malaysia", "Thailand", "Singapore"}


def place_names() -> dict[str, str]:
    """Every followed port id and chokepoint, with the name to show. Halves share one name."""
    ports = {port.id: HARBOURS.get(port.id, port.name) for port in load_ports()}
    return ports | {name: name for name in CHOKEPOINTS}


def source_of(place: str) -> tuple[str, str]:
    """The source of a place's ship counts and the start of its metric names."""
    return ("portwatch", "transits") if place in CHOKEPOINTS else ("portwatch_ports", "port_calls")


def coordinates() -> dict[str, tuple[float, float]]:
    return tomllib.loads((ROOT / "config" / "ports.toml").read_text())["coordinates"]


def exposure() -> pd.DataFrame:
    """One row per company, place and document. A link has no weight: it is not a share of trade."""
    names = place_names()
    rows = [
        {
            "ticker": link.ticker, "id": place, "place": names[place], "evidence": link.evidence, "url": link.url,
        }
        for link in load_links()
        for place in link.ports + link.chokepoints
    ]
    return pd.DataFrame(rows).drop_duplicates(["ticker", "place", "url", "evidence"], ignore_index=True)


def drop_bad_days(frame: pd.DataFrame) -> pd.DataFrame:
    """Leave out days when the counts are known to say something about receivers, not ships.

    These are the warnings in config/exposure.toml that have an end (blackouts, Mumbai, the
    Bosporus gap), the same gap in southeast Asia, and Malacca before its step up. Warnings
    without an end stay in and are shown beside the charts instead.
    """
    entity, day = frame["entity"], frame["observed_date"]
    southeast = [port.id for port in load_ports() if port.country in GAP_COUNTRIES]
    bad = entity.isin(southeast) & day.between(*GAP) | entity.eq("Malacca Strait") & day.lt(MALACCA_STEP)
    for warning in load_warnings():
        if warning.end:
            here = warning.places == ["all"] or entity.isin(warning.places)
            bad |= here & day.between(pd.Timestamp(warning.start), pd.Timestamp(warning.end))
    return frame[~bad]


def warnings_for(places: list[str], start: date, end: date) -> list[DataWarning]:
    """The data warnings that touch these places in this period."""
    return [
        warning for warning in load_warnings()
        if (warning.places == ["all"] or set(warning.places) & set(places))
        and warning.start <= end and (warning.end is None or warning.end >= start)
    ]
