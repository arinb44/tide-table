"""Writes the static page and its data: the results behind the price matrix, and the supply chain map.

    uv run python demo/export.py output/site

Without a folder it updates the data in demo/ itself. demo/refresh.sh runs it on a schedule.

Only results of our own calculation leave the database: ranges in percent, hit rates and skill. No
price and no daily return is written, because Yahoo's terms do not allow passing its data on. The map
gets classes and rounded shares instead of tonnes, because the terms of the IMF and the UN limit it too.
Reported strikes are left out: they are unconfirmed, and a snapshot cannot correct them.
"""

import itertools
import json
import shutil
import sys
from pathlib import Path

import pandas as pd

from pipeline.analysis import conflict, forecast, places, routes
from pipeline.config import load_commodities, load_companies
from pipeline.dashboard import world_map
from pipeline.db import connect

HERE = Path(__file__).parent
DRAWN = 25  # flows on the map, the largest first, as in the dashboard
SIZES = ((0.5, 1.0, "among the busiest"), (0.2, 0.35, "large"), (0.05, 0.12, "medium"), (0, 0.03, "small"))  # from this share of the largest, the drawn share, the word
WIDTHS = (1.0, 0.6, 0.35, 0.2, 0.1)


def clean(value, digits: int = 4):
    return None if pd.isna(value) else round(float(value), digits)


def export(result: dict) -> dict:
    companies = load_companies()
    industry = {company.ticker: company.industry for company in companies}
    title = {company.ticker: company.wikipedia_articles[0].split(" (")[0] for company in companies}
    forecasts = result["forecasts"].set_index(["name", "horizon"])
    scores = result["scores"].set_index(["name", "horizon"])
    locked = forecast.score(result["predictions"], locked=True).set_index(["name", "horizon"])

    past = result["predictions"].dropna(subset=["actual"]).join(forecasts["uses_model"], on=["name", "horizon"])
    low, high = (past[side].where(past["uses_model"], past[f"{side}_unchanged"]) for side in ("low", "high"))
    past = past.assign(inside=past["actual"].between(low, high), year=past["date"].dt.year)
    years = past.groupby(["name", "horizon", "year"])["inside"].agg(["mean", "size"])

    names = []
    for group in dict.fromkeys(industry.values()):
        names += [group, *(ticker for ticker in industry if industry[ticker] == group)]
    cells = []
    for name in names:
        for horizon in forecast.HORIZONS:
            now, before = forecasts.loc[(name, horizon)], scores.loc[(name, horizon)]
            after = locked.loc[(name, horizon)] if (name, horizon) in locked.index else {}
            cells.append({
                "name": name, "days": int(horizon),
                "low": clean(now["low"] / now["last"] - 1), "high": clean(now["high"] / now["last"] - 1), "uses_model": bool(now["uses_model"]),
                "before": {"inside": clean(before["coverage"]), "skill": clean(before["skill"]), "samples": int(before["separate_samples"])},
                "after": {"inside": clean(after["coverage"]), "skill": clean(after["skill"]), "samples": int(after["separate_samples"])} if len(after) else None,
                "years": [[int(year), clean(row["mean"], 3), int(row["size"])] for year, row in years.loc[(name, horizon)].iterrows()],
            })
    return {
        "as_of": f"{result['forecasts']['as_of'].max():%Y-%m-%d}",
        "names": [{"name": name, "title": title.get(name), "industry": industry.get(name)} for name in names],
        "cells": cells,
    }


def about(share: float) -> str:
    """A share to the nearest 5%."""
    return "under 5%" if share < 0.05 else "nearly all" if share > 0.975 else f"about {round(share * 20) * 5}%"


def largest(shares: pd.Series, count: int = 5) -> list[list[str]]:
    return [[name, about(share)] for name, share in shares.sort_values(ascending=False).head(count).items()]


def supply_chain(conn) -> dict:
    """One drawing and its cards for each commodity. Made by the dashboard's own map."""
    named, names = conflict.named(), places.place_names()
    troubled = {}
    for item in named:
        for place in item.places:
            troubled.setdefault(place, []).append(item.name)
    level = conflict.levels(conn).set_index("place")["level"]
    cargo = routes.cargo_now(conn).dropna(subset=["lat"])
    share = cargo["tonnes"].astype(float) / cargo.groupby("kind")["tonnes"].transform("max").astype(float)
    size = [next(size for size in SIZES if value >= size[0]) for value in share.fillna(0)]
    marks = cargo.assign(
        id=[f"place{at}" for at in range(len(cargo))], share=[drawn for _, drawn, _ in size], word=[word for *_, word in size],
        conflicts=[", ".join(dict.fromkeys(name for key in ids for name in troubled.get(key, []))) for ids in cargo["ids"]],
        level=[min((level.get(key, "unknown") for key in ids), key=["high", "raised", "normal", "unknown"].index) for ids in cargo["ids"]],
    )
    marks["named"] = marks["conflicts"] != ""
    marks["title"] = [f"{row.place}, {row.kind.lower()}, {row.word}" + (f", {row.conflicts}" if row.conflicts else "")
                      + (f", military activity in the news: {row.level}" if row.level in ("raised", "high") else "") for row in marks.itertuples()]
    where = places.coordinates()
    texts = {}
    for item in named:
        if item.places[0] in where:
            texts.setdefault(item.places[0], []).append(item.name)
    labels = pd.DataFrame(
        [{"lat": where[place][0], "lon": where[place][1], "text": ", ".join(found), "dy": 4, **(
            {"style": "war left", "dx": -26} if where[place][1] < -20 else {"style": "war", "dx": 26})} for place, found in texts.items()],
        columns=["lat", "lon", "text", "style", "dx", "dy"])
    return {
        "as_of": f"{cargo['as_of'].max():%Y-%m-%d}", "land": world_map._land(),
        "conflicts": [{"name": item.name, "since": f"{item.start:%Y-%m-%d}", "places": list(dict.fromkeys(names[place] for place in item.places)),
                       "sources": list(item.sources)} for item in named],
        "commodities": [found for commodity in load_commodities() if (found := drawing(conn, commodity, marks, labels, troubled))],
    }


def drawing(conn, commodity, marks: pd.DataFrame, labels: pd.DataFrame, troubled: dict) -> dict | None:
    trade = routes.trade(conn, commodity.id)
    if trade.empty:
        return None
    year = routes.best_year(routes.reported(trade, commodity), commodity)
    flows = routes.flows(trade, commodity.id, year)
    sea = flows[flows["route"].notna()]
    total, by_sea = flows["tonnes"].sum(), sea["tonnes"].sum()
    passed = routes.through(flows) / by_sea
    unsafe = sea["route"].map(lambda route: any(name in troubled for name in route.chokepoints))
    details = {row.id: card(row, commodity.name, year, float(passed.get(row.place, 0))) for row in marks.itertuples()}
    lines = world_map.stretches(sea.head(DRAWN), troubled)
    widest = max((line["tonnes"] for line in lines), default=1)
    legs = {(row.exporter, row.importer): set(itertools.pairwise(row.route.points)) for row in sea.head(DRAWN).itertuples()}
    ways = []  # for each line: 1 if its largest flow goes the way it is drawn, else -1
    for at, line in enumerate(lines):
        top = sorted(line["flows"], key=lambda flow: -flow[2])
        ways.append(1 if line["ends"] in legs[top[0][:2]] else -1)
        details[f"lane{at}"] = {
            "title": f"{commodity.name}, {year}", "texts": [f"Modelled route of {about(line['tonnes'] / by_sea)} of what goes by sea here. Largest first:"],
            "rows": [[f"{routes.country_name(a)} to {routes.country_name(b)}"] for a, b, _ in top[:6]],
            "notes": [f"and {len(top) - 6} smaller flows"] * (len(top) > 6)
                     + [f"{'All' if line['conflict'] == line['tonnes'] else 'Part'} of it passes a place with a named conflict."] * bool(line["conflict"]),
        }
        drawn = min(WIDTHS, key=lambda width: abs(width - line["tonnes"] / widest))
        line["conflict"] = drawn * (line["conflict"] / line["tonnes"] > 0.99 or bool(line["conflict"]) / 2)
        line["tonnes"] = drawn
    svg = world_map.draw(lines, marks, pd.DataFrame(), labels, f"World map: {len(marks)} followed ports and straits and the modelled sea routes of {commodity.name.lower()}")
    side = {way: flows.groupby(way)["tonnes"].sum().rename(routes.country_name) / total for way in ("exporter", "importer")}
    return {
        "name": commodity.name, "year": int(year), "svg": svg.replace(world_map._land(), "LAND"), "ways": ways, "details": details,
        "by_sea": about(by_sea / total), "in_conflict": about(sea.loc[unsafe, "tonnes"].sum() / total), "drawn": about(sea.head(DRAWN)["tonnes"].sum() / by_sea),
        "exporters": largest(side["exporter"]), "importers": largest(side["importer"]), "straits": largest(passed),
    }


def card(row, commodity: str, year: int, passed: float) -> dict:
    ways = ("in", "out") if row.kind == "Port" else ("through",)
    tonnes = {name: sum(getattr(row, f"{way}_{ship}") for way in ways) for ship, (_, name) in world_map.SHIPS.items()}
    tonnes = {name: value for name, value in tonnes.items() if value > 0}
    every = sum(tonnes.values())
    return {
        "title": row.place + (f", {row.country}" if row.country else ""), "texts": [f"{row.kind}, {row.word} on this map. Cargo by type of ship:"],
        "rows": [[name, about(value / every)] for name, value in sorted(tonnes.items(), key=lambda item: -item[1])],
        "notes": ([] if pd.isna(row.change) else [f"Cargo against a year ago: {round(row.change * 20) * 5:+d}%, to the nearest 5%."])
                 + [f"{commodity}, {year}: {about(passed)} of what goes by sea here would pass on the modelled routes."] * (passed > 0)
                 + [f"Named conflict: {row.conflicts}."] * bool(row.conflicts) + [f"Military activity in the news: {row.level}."]
                 + [f"Careful: {warning.note}" for warning in places.warnings_for(row.ids, (row.as_of - pd.Timedelta(days=28)).date(), row.as_of.date())],
    }


def write(folder: Path, name: str, data: dict) -> None:
    text = json.dumps(data, separators=(",", ":"), ensure_ascii=False, allow_nan=False)  # browsers cannot read NaN
    (folder / name).write_text(text)
    print(f"{name}: {(folder / name).stat().st_size / 1000:.0f} kB, as of {data['as_of']}")


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
    folder.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        conn.read_only = True
        ranges = export(forecast.price_matrix(conn))
        if any(cell["uses_model"] for cell in ranges["cells"]) or len(ranges["cells"]) != 51:
            sys.exit("index.html says the model beat “no change” in none of 51 cells. That changed: correct the text and this check.")
        write(folder, "data.json", ranges)
        write(folder, "map.json", supply_chain(conn))
    (folder / "coast.svg").write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-180 -84 360 142"><path d="{world_map._land()}"/></svg>')  # the shore, seen while the map loads
    for name in ("world_map.js", "world_map.css"):  # the dashboard's own, unchanged
        shutil.copy(Path(world_map.__file__).with_name(name), folder)
    if folder != HERE:
        for name in ("index.html", "demo.css", "demo.js", "tokens.css", "map_night.css", "lights.js", "overpass.woff2", "overpass-OFL.txt"):
            shutil.copy(HERE / name, folder)
