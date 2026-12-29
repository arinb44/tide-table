"""Military activity near the followed places: how much the news reports it, and named conflicts.

Everything counted here is a news REPORT read by GDELT's computers, not a confirmed event. Say so
in every label. Context for a reader, not a trading signal.
"""

import re
import tomllib
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import psycopg

from pipeline.analysis.places import coordinates, place_names
from pipeline.analysis.read import _frame
from pipeline.config import load_ports
from pipeline.connectors.portwatch import CHOKEPOINTS
from pipeline.db import ROOT

NEAR_KM = 200
WINDOW, USUAL = 7, 28  # days: now, and the days before it to compare with
FEWEST_NOW, FEWEST_USUAL = 4, 8  # days that must be loaded in each, or the level is unknown
# Level: (times the usual, reports above the usual). Both must be reached, or a place with one
# report a week would come out as high at the third.
HIGH = 3, 30
RAISED = 2, 20

# GDELT's country codes (FIPS, not ISO). A place also gets the reports from anywhere in its
# countries, because many reports name only the country or its capital.
WIDE = {  # too large for that: only reports near the place count
    "Australia", "Brazil", "Canada", "China", "India", "Indonesia", "Mexico", "Russia", "Russian Federation", "United States",
}
FIPS = {  # by PortWatch's country names, as in ports.toml
    "Algeria": "AG", "Angola": "AO", "Argentina": "AR", "Bahrain": "BA", "Bangladesh": "BG", "Belgium": "BE",
    "Bulgaria": "BU", "Cameroon": "CM", "Chile": "CI", "Colombia": "CO", "Costa Rica": "CS", "Côte d'Ivoire": "IV",
    "Cuba": "CU", "Denmark": "DA", "Djibouti": "DJ", "Dominican Republic": "DR", "Ecuador": "EC", "Egypt": "EG",
    "Finland": "FI", "France": "FR", "Gabon": "GB", "Georgia": "GG", "Germany": "GM", "Ghana": "GH", "Greece": "GR",
    "Guam": "GQ", "Guatemala": "GT", "Guinea": "GV", "Haiti": "HA", "Honduras": "HO", "Hong Kong SAR": "HK",
    "Iran": "IR", "Islamic Republic of Iran": "IR", "Iraq": "IZ", "Israel": "IS", "Italy": "IT", "Jamaica": "JM",
    "Japan": "JA", "Jordan": "JO", "Kenya": "KE", "Korea": "KS", "Kuwait": "KU", "Lebanon": "LE", "Liberia": "LI",
    "Libya": "LY", "Malaysia": "MY", "Malta": "MT", "Mauritania": "MR", "Morocco": "MO", "Mozambique": "MZ",
    "Namibia": "WA", "New Caledonia": "NC", "New Zealand": "NZ", "Nigeria": "NI", "Norway": "NO", "Oman": "MU",
    "Pakistan": "PK", "Panama": "PM", "Papua New Guinea": "PP", "Peru": "PE", "Philippines": "RP", "Poland": "PL",
    "Portugal": "PO", "Qatar": "QA", "Romania": "RO", "Saudi Arabia": "SA", "Senegal": "SG", "Sierra Leone": "SL",
    "Singapore": "SN", "South Africa": "SF", "Spain": "SP", "Sri Lanka": "CE", "Sweden": "SW",
    "Taiwan Province of China": "TW", "Tanzania": "TZ", "Thailand": "TH", "The Netherlands": "NL",
    "Trinidad and Tobago": "TD", "Tunisia": "TS", "Türkiye": "TU", "Ukraine": "UP", "United Arab Emirates": "AE",
    "United Kingdom": "UK", "Uruguay": "UY", "Venezuela": "VE", "Vietnam": "VM", "Yemen": "YM",
}
SHORES = {  # the countries on both sides of a chokepoint, without the wide ones
    "Suez Canal": ["EG"],
    "Panama Canal": ["PM"],
    "Bosporus Strait": ["TU"],
    "Bab el-Mandeb Strait": ["YM", "DJ", "ER"],
    "Malacca Strait": ["MY", "SN"],
    "Strait of Hormuz": ["IR", "MU", "AE"],
    "Cape of Good Hope": ["SF"],
    "Gibraltar Strait": ["SP", "MO", "GI"],
    "Dover Strait": ["UK", "FR"],
    "Oresund Strait": ["DA", "SW"],
    "Taiwan Strait": ["TW"],
    "Korea Strait": ["KS", "JA"],
    "Tsugaru Strait": ["JA"],
    "Luzon Strait": ["TW", "RP"],
    "Ombai Strait": ["TT"],
    "Torres Strait": ["PP"],
    "Magellan Strait": ["CI"],
    "Yucatan Channel": ["CU"],
    "Windward Passage": ["CU", "HA"],
    "Mona Passage": ["DR", "RQ"],
    "Balabac Strait": ["RP", "MY"],
    "Mindoro Strait": ["RP"],
    "Kerch Strait": ["UP"],
}


@dataclass(frozen=True)
class Conflict:
    """A named conflict and what its sources say about it. See config/conflicts.toml."""

    name: str
    start: date
    places: list[str]  # port ids and chokepoint names
    countries: list[str]  # ISO3
    summary: str
    sources: list[str]
    end: date | None = None  # None: no source says it is over


def load_conflicts() -> list[Conflict]:
    conflicts = [Conflict(**item) for item in tomllib.loads((ROOT / "config" / "conflicts.toml").read_text())["conflict"]]
    known = place_names()
    for conflict in conflicts:
        where = f"conflicts.toml, {conflict.name!r}"
        if unknown := [place for place in conflict.places if place not in known]:
            raise ValueError(f"{where}: unknown place {', '.join(unknown)}")
        if wrong := [code for code in conflict.countries if not re.fullmatch("[A-Z]{3}", code)]:
            raise ValueError(f"{where}: not an ISO3 country code: {', '.join(wrong)}")
        if not (conflict.sources and all(url.startswith("https://") for url in conflict.sources)):
            raise ValueError(f"{where}: needs at least one https source")
        if not (conflict.name and conflict.summary and conflict.countries) or (conflict.end and conflict.end < conflict.start):
            raise ValueError(f"{where}: no name, summary or country, or it ends before it starts")
    return conflicts


def named(on: date | None = None) -> list[Conflict]:
    """The conflicts going on that day, default today. Summaries are as of the last edit of the file."""
    on = on or _today()
    return [conflict for conflict in load_conflicts() if conflict.start <= on and (conflict.end is None or on <= conflict.end)]


def events(conn: psycopg.Connection, as_of: date | None = None, days: int = WINDOW) -> pd.DataFrame:
    """News reports that became public in the last `days` days, as known at the end of as_of.

    Where whole_country is true the report names no place: do not draw it as a point.
    """
    as_of = as_of or _today()
    return _frame(conn, """
        SELECT day, first_public, code, lat, lon, country, whole_country, place, reports, mentions, url FROM conflict_events
        WHERE first_public > %s AND first_public <= %s ORDER BY first_public, mentions""",
        [as_of - timedelta(days=days), as_of])


def levels(conn: psycopg.Connection, as_of: date | None = None) -> pd.DataFrame:
    """How much military activity the news reports near each place, against the place's own past.

    reports_7d  news reports made public in the last 7 days, near the place or in its countries
    usual_7d    what as many days brought on average over the 28 days before
    level       "high", "raised", "normal", or "unknown" when too few days are loaded
    newest      the last day whose news is loaded, None if there is none

    "normal" does not mean peaceful: a place where a war has gone on for months is normal too.
    Those are in named().
    """
    as_of = as_of or _today()
    start = as_of - timedelta(days=WINDOW)  # the window begins after this day
    # A file is public the day after its day.
    loaded = [day for (day,) in conn.execute(
        "SELECT day + 1 FROM conflict_days WHERE day + 1 > %s AND day + 1 <= %s ORDER BY day",
        [start - timedelta(days=USUAL), as_of])]
    now = sum(day > start for day in loaded)
    before = len(loaded) - now
    found = events(conn, as_of, WINDOW + USUAL)
    recent = found["first_public"].to_numpy() > start if len(found) else np.array([], dtype=bool)
    exact = ~found["whole_country"].to_numpy(bool)
    rows = []
    where, countries = coordinates(), _countries()
    for place in place_names():
        here = found["country"].isin(countries[place]).to_numpy()
        if place in where:
            here = here | exact & (_km(*where[place], found["lat"].to_numpy(float), found["lon"].to_numpy(float)) <= NEAR_KM)
        reports = int(found["reports"][here & recent].sum())
        usual = int(found["reports"][here & ~recent].sum()) / before * now if before else 0.0
        level = "unknown" if now < FEWEST_NOW or before < FEWEST_USUAL else _level(reports, usual)
        rows.append((place, reports, round(usual, 1), level, loaded[-1] - timedelta(days=1) if loaded else None))
    return pd.DataFrame(rows, columns=["place", "reports_7d", "usual_7d", "level", "newest"])


def _level(reports: int, usual: float) -> str:
    for name, (times, above) in (("high", HIGH), ("raised", RAISED)):
        if reports >= times * usual and reports - usual >= above:
            return name
    return "normal"


def _countries() -> dict[str, list[str]]:
    # shortcut: a country missing from FIPS leaves its ports with nearby reports only; the test names it
    ports = {port.id: [FIPS[port.country]] if port.country in FIPS else [] for port in load_ports()}
    return ports | {name: SHORES.get(name, []) for name in CHOKEPOINTS}


def _km(lat: float, lon: float, lats: np.ndarray, lons: np.ndarray) -> np.ndarray:
    """Great-circle distance, right across the date line too."""
    a, b = np.radians(lat), np.radians(lats)
    half = np.sin((b - a) / 2) ** 2 + np.cos(a) * np.cos(b) * np.sin(np.radians(lons - lon) / 2) ** 2
    return 2 * 6371 * np.arcsin(np.sqrt(half))


def _today() -> date:
    return datetime.now(UTC).date()
