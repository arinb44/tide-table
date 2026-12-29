"""The world map of the supply chain page: an SVG drawn here, moved by world_map.js. No map tiles and no network.

Markers and lines keep their size in pixels at every zoom. Everything from the database, the settings or the internet
reaches the page in one of two ways: escaped into the SVG by _text(), or as data that the script writes as plain text.
"""

import itertools
import json
from functools import lru_cache
from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st

from pipeline.analysis import routes

HERE = Path(__file__).parent
TOP, BOTTOM = 80, -58  # latitudes; nothing followed lies outside
SHIPS = {  # type of ship: its letter on the map, its name
    "container": ("C", "Containers"), "tanker": ("T", "Tankers"), "dry_bulk": ("B", "Dry bulk"),
    "general_cargo": ("G", "General cargo"), "roro": ("V", "Vehicles (ro-ro)"),
}
SMALLEST = 6.5  # radius of a place in pixels that still holds its letter
LARGEST = {"Port": 20, "Strait": 12}  # straits small and below, or they hide the ports beside them
THICKEST = 14  # pixels, the busiest stretch of sea
STRIKES = 300  # points drawn at most
_component = st.components.v2.component("supply_chain_map", css=(HERE / "world_map.css").read_text(), js=(HERE / "world_map.js").read_text())


def show(svg: str, details: dict[str, dict], colors: dict[str, str]) -> None:
    _component(key="supply chain map", data={"svg": svg, "details": details, "colors": colors})


def million(tonnes: float) -> str:
    """A weight a person can read."""
    if pd.isna(tonnes):
        return "unknown"
    for size, unit in ((1e9, "billion t"), (1e6, "million t"), (1e3, "thousand t")):
        if tonnes >= size:
            return f"{tonnes / size:,.3g} {unit}" if tonnes < 100 * size else f"{tonnes / size:,.0f} {unit}"
    return f"{tonnes:,.0f} t"


def stretches(shown: pd.DataFrame, troubled: dict[str, list[str]]) -> list[dict]:
    """The lanes that these flows use, each with the tonnes that pass it, and those whose route meets a named conflict."""
    found = {}
    for row in shown.itertuples():
        if row.route is None:
            continue
        in_conflict = any(name in troubled for name in row.route.chokepoints)
        for one, other in itertools.pairwise(row.route.points):
            stretch = found.setdefault(tuple(sorted((one, other))), {"tonnes": 0, "conflict": 0, "flows": []})
            stretch["tonnes"] += row.tonnes
            stretch["conflict"] += row.tonnes * in_conflict
            stretch["flows"].append((row.exporter, row.importer, row.tonnes))
    return [{"ends": ends, **stretch} for ends, stretch in found.items()]


def draw(lines: list[dict], places: pd.DataFrame, strikes: pd.DataFrame, names: pd.DataFrame, label: str) -> str:
    """The whole map. `places` needs id, order and title, `names` are texts at a point."""
    widest = max((line["tonnes"] for line in lines), default=1)
    parts = [
        f'<svg viewBox="-180 {-TOP} 360 {TOP - BOTTOM}" role="group" aria-label="{_text(label)}">',
        f'<path class="land" d="{_land()}"/>', '<g class="routes">',
    ]
    for kind, key in (("route", "tonnes"), ("route conflict", "conflict")):
        for line in lines:
            if line[key]:
                parts.append(f'<path class="{kind}" stroke-width="{max(1.2, THICKEST * line[key] / widest):.1f}" d="{_line(line["ends"])}"/>')
    parts.append("</g>")
    parts += [f'<path class="hit" data-id="lane{at}" d="{_line(line["ends"])}"/>' for at, line in enumerate(lines)]
    parts += [_mark(f"strike{row.Index}", row.lat, row.lon, '<path class="strike" d="M-3-3L3 3M-3 3L3-3"/>', "small") for row in strikes.itertuples()]
    for row in places.sort_values("kind", ascending=False, kind="stable").itertuples():
        size = SMALLEST if pd.isna(row.share) else max(SMALLEST, LARGEST[row.kind] * row.share ** 0.5)
        shape = f'<circle r="{size:.1f}"/>' if row.kind == "Port" else f'<path d="M0-{size:.1f}L{size:.1f} 0L0 {size:.1f}L-{size:.1f} 0Z"/>'
        ring = f'<circle class="named" r="{size + 4:.1f}"/>' if row.named else ""
        badge = {"high": "!!", "raised": "!"}.get(row.level, "")
        letter = SHIPS[row.main][0] if row.main in SHIPS else "?"
        inner = (
            f'{ring}<g class="{row.main if row.main in ("container", "tanker", "dry_bulk") else "other"}">{shape}</g><text class="letter">{letter}</text>'
            + (f'<text class="badge" x="{size * 0.7 + 2:.1f}" y="{-size * 0.7 - 2:.1f}">{badge}</text>' if badge else "")
        )
        parts.append(_mark(row.id, row.lat, row.lon, inner, "place", f' role="button" tabindex="-1" aria-label="{_text(row.title)}"'))
    for row in names.itertuples():
        parts.append(_mark("", row.lat, row.lon, f'<text class="{_text(row.style)}" x="{row.dx}" y="{row.dy}">{_text(row.text)}</text>', "name"))
    return "".join([*parts, "</svg>"])


def _mark(key: str, lat: float, lon: float, inner: str, style: str, more: str = "") -> str:
    """A sign that keeps its size: the script scales the inner group against the zoom."""
    return f'<g class="mark {style}" data-id="{_text(key)}" transform="translate({lon:.2f} {-lat:.2f})"{more}><g class="px">{inner}</g></g>'


def _line(ends: tuple) -> str:
    return "".join("M" + "L".join(f"{lon:.2f} {-lat:.2f}" for lat, lon in piece) for piece in routes.split(list(ends)))


def _text(value) -> str:
    return escape(str(value), quote=True)


@lru_cache(maxsize=1)
def _land() -> str:
    """Natural Earth's outline of the land, which is in the public domain."""
    shapes = [feature["geometry"] for feature in json.loads((HERE / "land.geojson").read_text())["features"]]
    areas = [area for shape in shapes for area in ([shape["coordinates"]] if shape["type"] == "Polygon" else shape["coordinates"])]
    return "".join("M" + "L".join(f"{lon:.1f} {-lat:.1f}" for lon, lat, *_ in ring) + "Z" for area in areas for ring in area)
