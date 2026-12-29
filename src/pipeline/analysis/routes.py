"""Likely sea routes between countries, how much of a commodity they carry, and the cargo at the followed places.

A route is MODELLED: the shortest way over the hand-made lanes in config/lanes.toml, between the main ports of two
countries. Nobody observed these voyages, and since the wars at Hormuz and in the Red Sea many ships go another way.
Say so wherever a route is shown.
"""

import heapq
import itertools
import math
import tomllib
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
import pandas as pd
import psycopg

from pipeline.analysis import places, read, signals
from pipeline.config import Commodity, load_ports
from pipeline.connectors.portwatch import CHOKEPOINTS
from pipeline.db import ROOT

Point = tuple[float, float]  # latitude, longitude
SHIPS = ("container", "tanker", "dry_bulk", "general_cargo", "roro")  # PortWatch's types that do not overlap
MOST = 0.75  # share of a commodity's importers that must have reported a year before it is the one to show


@dataclass(frozen=True)
class Route:
    points: list[Point]  # from coast to coast
    chokepoints: list[str]  # in the order they are passed
    km: float
    leaves: str  # the coast's name
    arrives: str


@dataclass(frozen=True)
class Overland:
    """Countries that trade mainly, or partly, without a sea voyage."""

    why: str
    partly: bool = False
    between: list[str] = field(default_factory=list)
    from_: list[str] = field(default_factory=list)
    to: list[str] = field(default_factory=list)
    only: list[str] = field(default_factory=list)  # commodities, or empty for all

    def fits(self, exporter: str, importer: str, commodity: str | None) -> bool:
        pair = exporter in self.between and importer in self.between or exporter in self.from_ and importer in self.to
        return pair and (not self.only or commodity in self.only)


@lru_cache(maxsize=1)
def lanes() -> dict:
    """config/lanes.toml, checked. A mistake in it raises an error."""
    found = tomllib.loads((ROOT / "config" / "lanes.toml").read_text())
    waypoints, coasts, countries = found["waypoints"], found["coasts"], found["countries"]
    joined = {name: [] for name in waypoints}
    for start, end, *passed in found["edges"]:
        if unknown := ({start, end} - waypoints.keys()) | (set(passed) - CHOKEPOINTS.keys()):
            raise ValueError(f"lanes.toml: a lane names {', '.join(sorted(unknown))}, which does not exist")
        km = _km(waypoints[start], waypoints[end])
        for here, there in ((start, end), (end, start)):
            joined[here].append((there, km, passed[0] if passed else None))
    for name, (_, _, *near) in coasts.items():
        if not near or set(near) - waypoints.keys():
            raise ValueError(f"lanes.toml: coast {name!r} is joined to no waypoint, or to one that does not exist")
    if unknown := {name for block in found["avoid"] for name in block["chokepoints"]} - CHOKEPOINTS.keys():
        raise ValueError(f"lanes.toml: unknown chokepoint {', '.join(sorted(unknown))}")
    used = [name for country in countries.values() for key in ("coasts", "exports", "imports") for name in country.get(key, [])]
    used += [name for by_country in found["exports_of"].values() for names in by_country.values() for name in names]
    if unknown := set(used) - coasts.keys():
        raise ValueError(f"lanes.toml: unknown coast {', '.join(sorted(unknown))}")
    overland = [Overland(**{"from_" if key == "from" else key: value for key, value in block.items()}) for block in found["overland"]]
    return {**found, "joined": joined, "overland": overland}


def country_name(code: str) -> str:
    return lanes()["countries"].get(code, {}).get("name", code)


def overland(exporter: str, importer: str, commodity: str | None = None) -> Overland | None:
    return next((block for block in lanes()["overland"] if block.fits(exporter, importer, commodity)), None)


@lru_cache(maxsize=None)
def route(exporter: str, importer: str, commodity: str | None = None) -> Route | None:
    """The shortest way by sea between two countries (ISO3), or None. note() then says why.

    With a commodity it starts where that commodity leaves the country, and keeps off straits its ships do not use.
    """
    by_land, countries = overland(exporter, importer, commodity), lanes()["countries"]
    if exporter == importer or by_land and not by_land.partly or not {exporter, importer} <= countries.keys():
        return None
    out, back = countries[exporter], countries[importer]
    starts = lanes()["exports_of"].get(commodity, {}).get(exporter) or out.get("exports") or out["coasts"]
    ends = back.get("imports") or back["coasts"]
    avoid = [name for block in lanes()["avoid"] if commodity in block["only"] and exporter in block.get("from", [exporter])
             and importer in block.get("to", [importer]) for name in block["chokepoints"]]
    return _shortest(starts, ends, avoid)


def note(exporter: str, importer: str, commodity: str | None = None) -> str:
    """What a reader must know about this pair's route, or why there is none."""
    countries = lanes()["countries"]
    if unknown := [code for code in (exporter, importer) if code not in countries]:
        return f"No route: {' and '.join(unknown)} has no port in config/lanes.toml"
    by_land = overland(exporter, importer, commodity)
    if by_land and not by_land.partly:
        return f"Not by sea: {by_land.why}"
    if route(exporter, importer, commodity) is None:
        return "No route: both use the same port"
    own_coast = exporter in lanes()["exports_of"].get(commodity, {})  # such as Congo's for its oil, but not for its copper
    inland = [f"{countries[code]['name']}'s goods reach the port through {countries[code]['via']}"
              for code in (exporter, importer) if "via" in countries[code] and not (code == exporter and own_coast)]
    notes = "; ".join(([by_land.why] if by_land else []) + inland)
    return notes[:1].upper() + notes[1:]


def _shortest(starts: list[str], ends: list[str], avoid: list[str]) -> Route | None:
    coasts, waypoints, joined = lanes()["coasts"], lanes()["waypoints"], lanes()["joined"]
    if set(starts) & set(ends):
        return None
    last = {}  # waypoint: the coasts it leads to
    for name in ends:
        for near in coasts[name][2:]:
            last.setdefault(near, []).append((name, _km(waypoints[near], coasts[name])))
    queue = [(_km(coasts[name], waypoints[near]), (name, near), ()) for name in starts for near in coasts[name][2:]]
    heapq.heapify(queue)
    done = set()
    while queue:
        km, path, passed = heapq.heappop(queue)
        here = path[-1]
        if here in coasts:
            points = [tuple(coasts[here if at else path[0]][:2]) if at in (0, len(path) - 1) else tuple(waypoints[name]) for at, name in enumerate(path)]
            return Route(points, list(passed), km, path[0], here)
        if here in done:
            continue
        done.add(here)
        for name, further in last.get(here, []):
            heapq.heappush(queue, (km + further, (*path, name), passed))
        for there, further, strait in joined[here]:
            if there not in done and strait not in avoid:
                heapq.heappush(queue, (km + further, (*path, there), (*passed, strait) if strait else passed))
    return None


def _km(one: list[float], other: list[float]) -> float:
    """Great-circle distance."""
    a, b = math.radians(one[0]), math.radians(other[0])
    half = math.sin((b - a) / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(math.radians(other[1] - one[1]) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(half))


def split(points: list[Point]) -> list[list[Point]]:
    """The line in pieces that end at the date line, so none runs across the whole map."""
    pieces = [[points[0]]]
    for (lat, lon), (next_lat, next_lon) in itertools.pairwise(points):
        if abs(next_lon - lon) > 180:
            edge = math.copysign(180, lon)
            beyond = next_lon + 2 * edge  # the next point, as if the map went on
            middle = lat + (next_lat - lat) * (edge - lon) / (beyond - lon)
            pieces[-1].append((middle, edge))
            pieces.append([(middle, -edge)])
        pieces[-1].append((next_lat, next_lon))
    return pieces


# how much goes where


def trade(conn: psycopg.Connection, commodity: str) -> pd.DataFrame:
    """Every reported flow of a commodity: exporter, importer, year, tonnes (missing if no weight) and usd."""
    tonnes, usd = (
        read.every(conn, "comtrade", f"imports_{commodity}_{unit}").set_index(["entity", "observed_date"])["value"] for unit in ("tonnes", "usd")
    )
    table = pd.DataFrame({"tonnes": tonnes, "usd": usd}).reset_index()
    pairs = table["entity"].str.split(">", expand=True).reindex(columns=[0, 1])
    return pd.DataFrame({
        "exporter": pairs[0], "importer": pairs[1], "year": pd.to_datetime(table["observed_date"]).dt.year,
        "tonnes": table["tonnes"], "usd": table["usd"],
    })


def reported(table: pd.DataFrame, commodity: Commodity) -> dict[int, list[str]]:
    """The importers whose figures are there, per year, newest first."""
    return {int(year): sorted(set(rows["importer"]) & set(commodity.importers)) for year, rows in reversed(list(table.groupby("year")))}


def best_year(by_year: dict[int, list[str]], commodity: Commodity) -> int:
    """The newest year that most importers have reported, or else the fullest one."""
    full = [year for year, importers in by_year.items() if len(importers) >= MOST * len(commodity.importers)]
    return full[0] if full else max(by_year, key=lambda year: len(by_year[year]))


def flows(table: pd.DataFrame, commodity: str, year: int) -> pd.DataFrame:
    """One year's flows with a weight, largest first, each with its modelled route or None."""
    rows = table[(table["year"] == year) & table["tonnes"].notna()].sort_values("tonnes", ascending=False, ignore_index=True)
    pairs = list(zip(rows["exporter"], rows["importer"]))
    return rows.assign(route=pd.Series([route(*pair, commodity) for pair in pairs], dtype=object), note=[note(*pair, commodity) for pair in pairs])


def through(table: pd.DataFrame) -> pd.Series:
    """Tonnes that pass each chokepoint if every one of these flows takes its modelled route, largest first."""
    tonnes = {}
    for found, amount in zip(table["route"], table["tonnes"]):
        for name in found.chokepoints if found else ():
            tonnes[name] = tonnes.get(name, 0) + amount
    return pd.Series(tonnes, dtype=float).sort_values(ascending=False)


# the followed places


def cargo_now(conn: psycopg.Connection) -> pd.DataFrame:
    """Cargo by type of SHIP at each followed port and strait that has data: newest 28-day average, tonnes per day.

    Not by commodity: PortWatch does not say that, and no free source was found for ports worldwide. Columns in_<type> and out_<type> are for ports and through_<type>
    for straits; year_ago is the total of the same weeks a year earlier. A number is missing if fewer than 24 of the 28
    days are there, and lat and lon if config/ports.toml has no coordinates. Harbours that PortWatch splits are added up.
    """
    names, where = places.place_names(), places.coordinates()
    country = {names[port.id]: port.country for port in load_ports()}
    rows = []
    for source, kind, words in (("portwatch_ports", "Port", {"in": "imports", "out": "exports"}), ("portwatch", "Strait", {"through": "trade_volume"})):
        metrics = {f"{word}_{ship}_tonnes": f"{way}_{ship}" for way, word in words.items() for ship in (*SHIPS, "total")}
        found = read.recent(conn, source, list(metrics), signals.YEAR + signals.WINDOW)
        found = found[found["entity"].isin(names)]
        newest = found.groupby(found["entity"].map(names))["observed_date"].max()
        averages = {
            metrics[metric]: signals.smooth(signals.add_up(part.pivot(index="observed_date", columns="entity", values="value"), names))
            for metric, part in places.drop_bad_days(found).groupby("metric")
        }

        def add(ships, day) -> float:
            return sum(averages[f"{way}_{ships}"][place].get(day, np.nan) if place in averages.get(f"{way}_{ships}", ()) else np.nan for way in words)

        for place, day in newest.items():
            now, before = add("total", day), add("total", day - pd.Timedelta(days=signals.YEAR))
            by_ship = {ship: amount for ship in SHIPS if (amount := add(ship, day)) > 0}
            ids = [key for key, name in names.items() if name == place]
            lat, lon = where.get(ids[0], (np.nan, np.nan))
            rows.append({
                "place": place, "kind": kind, "country": country.get(place, ""), "ids": ids, "lat": lat, "lon": lon,
                "tonnes": now, "year_ago": before, "change": now / before - 1 if before > 0 else np.nan,
                "main": max(by_ship, key=by_ship.get) if by_ship else None, "as_of": day,
                **{column: table[place].get(day, np.nan) for column, table in averages.items() if place in table},
            })
    columns = ["place", "kind", "country", "ids", "lat", "lon", "tonnes", "year_ago", "change", "main", "as_of",
               *(f"{way}_{ship}" for way in ("in", "out", "through") for ship in ("total", *SHIPS))]
    return pd.DataFrame(rows, columns=columns).sort_values(["kind", "tonnes"], ascending=[True, False], ignore_index=True)
