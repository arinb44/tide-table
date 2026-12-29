"""The supply chain map: cargo at the followed ports, one commodity's likely sea routes, and conflicts beside them."""

import pandas as pd
import psycopg
import streamlit as st

from pipeline.analysis import conflict, places, read, routes
from pipeline.config import load_commodities
from pipeline.connectors import portwatch
from pipeline.dashboard import common, world_map
from pipeline.dashboard.world_map import SHIPS, million

DRAWN = 25  # flows on the map at once, the largest first
STRIKES = {"195": "from the air", "1951": "from the air", "1952": "from the air, by drone", "194": "with artillery or tanks"}  # GDELT's codes


def conflicts(conn) -> tuple[pd.DataFrame, pd.DataFrame] | None:
    """The level of each place and the reported strikes, or None if the tables are not there yet."""
    try:
        with conn.transaction():
            return conflict.levels(conn), conflict.events(conn)
    except psycopg.errors.UndefinedTable:
        return None


def strike_points(events: pd.DataFrame) -> pd.DataFrame:
    """One row per point with reported strikes. A report that names only a country is not a point."""
    found = events[events["code"].isin(STRIKES) & ~events["whole_country"].astype(bool)].sort_values("mentions", ascending=False)
    return found.assign(how=found["code"].map(STRIKES)).groupby(["lat", "lon"], as_index=False).agg(
        place=("place", "first"), reports=("reports", "sum"), first_day=("day", "min"), last_day=("day", "max"),
        how=("how", lambda kinds: ", ".join(sorted(set(kinds)))), url=("url", "first"),
    ).sort_values("reports", ascending=False, ignore_index=True)


def place_card(row, unit_of_year: str) -> dict:
    """What a place shows on hover and click. The same numbers are in the table below the map."""
    ways = ("in", "out") if row.kind == "Port" else ("through",)
    split = [(name, *(million(getattr(row, f"{way}_{ship}")) for way in ways)) for ship, (_, name) in SHIPS.items()]
    notes = []
    if row.modelled > 0:
        notes.append(f"{unit_of_year}: {million(row.modelled)} a year would pass here on the modelled routes.")
    if row.conflicts:
        notes.append(f"Named conflict: {row.conflicts}.")
    notes.append(f"Military activity in the news: {row.level}" + (f", {row.reports_7d:,.0f} reports in 7 days, usual {row.usual_7d:,.0f}." if row.level != "unknown" else "."))
    return {
        "title": row.place + (f", {row.country}" if row.country else ""),
        "texts": ["Tonnes per day by type of ship, 28-day average"],
        "rows": [("", "In", "Out") if len(ways) == 2 else ("", "Through"), ("All ships", *(million(getattr(row, f"{way}_total")) for way in ways)), *split],
        "notes": [f"Against a year ago: {common.percent(row.change)}. Data up to {common.day(row.as_of)}.", *notes, *([row.data_warning] if row.data_warning else [])],
    }


common.start("Supply chain map", "Where do key commodities move by sea, and where is that disrupted?")
st.info(
    "**Read this first.** Circles and diamonds show cargo by type of *ship*: this data does not say which commodity passes a port."
    " Routes are *modelled* from yearly trade between countries: the normal shortest way between main ports, not observed voyages."
    " Hormuz, Suez and Bab el-Mandeb are disrupted, so many ships now go another way. Conflict marks count *news reports*, not confirmed events."
)

# filters
commodities = {commodity.id: commodity for commodity in load_commodities()}
one, two, three, four = st.columns([3, 2, 4, 3], vertical_alignment="bottom")
chosen = commodities[one.selectbox("Commodity", commodities, format_func=lambda key: commodities[key].name)]
trade = common.query(routes.trade, chosen.id)
year, flows, shown = None, None, pd.DataFrame(columns=["exporter", "importer", "tonnes", "route"])
if len(trade):
    by_year = routes.reported(trade, chosen)
    best = routes.best_year(by_year, chosen)
    year = two.selectbox("Year of trade", by_year, index=list(by_year).index(best), key=f"year {chosen.id}")
    flows = routes.flows(trade, chosen.id, year)
    by_sea = flows[flows["route"].notna()].head(DRAWN)
    pairs = {f"{routes.country_name(row.exporter)} to {routes.country_name(row.importer)}": row.Index for row in by_sea.itertuples()}
    everything = f"The {len(by_sea)} largest by sea"
    picked = three.selectbox("Routes to draw", [everything, *pairs], key=f"routes {chosen.id} {year}")
    shown = by_sea if picked == everything else by_sea.loc[[pairs[picked]]]
show_strikes = four.toggle("Reported strikes, last 7 days", value=True)

# conflicts
named = conflict.named()
troubled = {}  # place id: the names of its conflicts
for item in named:
    for place in item.places:
        troubled.setdefault(place, []).append(item.name)
news = common.query(conflicts)
levels, events = news if news else (pd.DataFrame(columns=["place", "reports_7d", "usual_7d", "level", "newest"]), None)
newest_news = levels["newest"].max() if len(levels) and levels["newest"].notna().any() else None
strikes = strike_points(events) if events is not None and len(events) else pd.DataFrame(columns=["lat", "lon", "place", "reports", "first_day", "last_day", "how", "url"])

if named:
    label = " · ".join(f"{item.name} (since {common.day(item.start)})" for item in named)
    with st.expander(f"Named conflicts now: {label}", icon=":material/warning:"):
        names = places.place_names()
        for item in named:
            where = ", ".join(dict.fromkeys(names[place] for place in item.places))
            links = ", ".join(f"[source {at}]({url})" for at, url in enumerate(item.sources, 1))
            st.markdown(f"**{item.name}**, since {common.day(item.start)}. Followed places: {where}.  \n{item.summary} ({links})".replace("$", r"\$"))
if newest_news is None:
    st.info("No conflict news stored yet, so levels are unknown. Load it, which takes about 10 minutes the first time: `uv run pipeline migrate` and `uv run pipeline conflicts`")
elif (pd.Timestamp.now() - pd.Timestamp(newest_news)).days > conflict.WINDOW:
    st.info(f"The conflict news ends on {common.day(newest_news)}, so there are no strikes of the last 7 days to show. Load the rest with: `uv run pipeline conflicts`")

# places
cargo = common.query(routes.cargo_now)
if cargo.empty:
    common.missing("cargo at ports and straits", "portwatch_ports` and `uv run pipeline ingest portwatch")
modelled = routes.through(flows) if flows is not None else pd.Series(dtype=float)
level_of = levels.set_index("place")
worst = {"high": 0, "raised": 1, "normal": 2, "unknown": 3}


def level_at(ids: list[str]) -> dict:
    """A harbour's halves lie side by side, so the one with the higher level speaks for both."""
    rows = [level_of.loc[key] for key in ids if key in level_of.index]
    found = min(rows, key=lambda row: worst[row["level"]], default={"level": "unknown", "reports_7d": None, "usual_7d": None})
    return {name: found[name] for name in ("level", "reports_7d", "usual_7d")}


cargo = cargo.join(pd.DataFrame([level_at(ids) for ids in cargo["ids"]], index=cargo.index, columns=["level", "reports_7d", "usual_7d"]))
cargo["conflicts"] = [", ".join(dict.fromkeys(name for key in ids for name in troubled.get(key, []))) for ids in cargo["ids"]]
cargo["modelled"] = cargo["place"].map(modelled).fillna(0)
cargo["data_warning"] = [
    " ".join(warning.note for warning in places.warnings_for(ids, (day - pd.Timedelta(days=28)).date(), day.date())) for ids, day in zip(cargo["ids"], cargo["as_of"])
]
newest = cargo["as_of"].max() if len(cargo) else None
if len(cargo) and common.is_paused(newest, portwatch.LATEST.days):
    st.info(common.PAUSE)

# the map
lines = world_map.stretches(shown, troubled)
details = {}
for at, line in enumerate(lines):
    top = sorted(line["flows"], key=lambda flow: -flow[2])
    details[f"lane{at}"] = {
        "title": f"{chosen.name}, {year}: {million(line['tonnes'])} a year here",
        "texts": ["If every flow drawn takes its modelled route"],
        "rows": [(f"{routes.country_name(a)} to {routes.country_name(b)}", million(tonnes)) for a, b, tonnes in top[:6]],
        "notes": [f"and {len(top) - 6} smaller flows"] * (len(top) > 6)
                 + ["Their routes pass a place with a named conflict." if line["conflict"] == line["tonnes"]
                    else f"{million(line['conflict'])} of it passes a place with a named conflict."] * bool(line["conflict"]),
    }
marks = cargo.assign(
    id=[f"place{at}" for at in range(len(cargo))], named=cargo["conflicts"] != "",
    share=cargo["tonnes"].astype(float) / cargo.groupby("kind")["tonnes"].transform("max").astype(float),
)
for row in marks.itertuples():
    details[row.id] = place_card(row, f"{chosen.name}, {year}")
marks["title"] = [
    f"{row.place}, {row.kind.lower()}, {million(row.tonnes)} a day" + (f", mostly {SHIPS[row.main][1].lower()}" if row.main else "")
    + (f", {row.conflicts}" if row.conflicts else "") for row in marks.itertuples()
]
drawn_strikes = strikes.head(world_map.STRIKES) if show_strikes else strikes.head(0)
for row in drawn_strikes.itertuples():
    days = common.day(row.first_day) if row.first_day == row.last_day else f"{common.day(row.first_day)} to {common.day(row.last_day)}"
    details[f"strike{row.Index}"] = {
        "title": row.place or "Unnamed place", "texts": ["News reports of strikes, not confirmed events"], "url": row.url,
        "rows": [("Reports", f"{row.reports:,}"), ("Days", days), ("How", row.how)],
    }
where = places.coordinates()
texts = {}  # where a conflict's name goes: beside the first of its places
for item in named:
    if item.places[0] in where:
        texts.setdefault(item.places[0], []).append(item.name)
names = [{"lat": where[place][0], "lon": where[place][1], "text": ", ".join(found), "style": "war left" if where[place][1] < -20 else "war", "dx": -26 if where[place][1] < -20 else 26, "dy": 4}
         for place, found in texts.items()]
blue, orange, green = common.palette()
colors = {
    "container": blue, "tanker": orange, "dry_bulk": green, "other": common.GREY, "conflict": "#eb6263" if common.is_dark() else "#dc3c3d",
    "route": "#9887ef" if common.is_dark() else "#6a4ce2", "land": "#333333" if common.is_dark() else "#e6e6e6", "coast": "#5a5a5a" if common.is_dark() else "#b5b5b5",
}
about = f"World map: {len(cargo)} followed ports and straits" + (f" and the modelled sea routes of {chosen.name.lower()}" if len(shown) else "")
world_map.show(world_map.draw(lines, marks.dropna(subset=["lat"]), drawn_strikes, pd.DataFrame(names, columns=["lat", "lon", "text", "style", "dx", "dy"]), about), details, colors)

caption = [
    f"Circle size: tonnes in and out per day, 28-day average to {common.day(newest)}, largest {million(cargo.loc[cargo['kind'] == 'Port', 'tonnes'].max())}."
    " Diamonds have a scale of their own. Very small places are drawn a little larger, so that they can be seen."
] if len(cargo) else []
if lost := list(marks.loc[marks["lat"].isna(), "place"]):
    caption.append(f"Not on the map, because config/ports.toml has no coordinates for them: {', '.join(lost)}.")
if lines:
    caption.append(f"Line width: tonnes of {chosen.name.lower()} in {year} on that stretch, widest {million(max(line['tonnes'] for line in lines))} a year."
                   f" The flows drawn are {shown['tonnes'].sum() / flows.loc[flows['route'].notna(), 'tonnes'].sum():.0%} of what goes by sea here; a place's card counts all of them.")
if len(strikes) > world_map.STRIKES and show_strikes:
    caption.append(f"Strikes: the {world_map.STRIKES} points with most reports, of {len(strikes):,}.")
used = ["portwatch", *(["comtrade"] if lines else []), *(["conflicts"] if newest_news is not None else [])]
st.caption(" ".join([*caption, *(f"{common.CREDIT[source]}." for source in used), "Land: Natural Earth. The same numbers are in the tables below."]))

# the commodity
st.header(chosen.name)
if flows is None:
    common.missing(f"trade in {chosen.name.lower()}", "comtrade")
else:
    absent = [routes.country_name(code) for code in chosen.importers if code not in by_year[year]]
    total, sea = flows["tonnes"].sum(), flows.loc[flows["route"].notna(), "tonnes"].sum()
    unsafe = flows["route"].map(lambda found: [name for name in found.chokepoints if name in troubled] if found else [])
    for column, name, value in zip(st.columns(3), (f"Imports followed, {year}", "With a sea route here", "Route passes a named conflict"),
                                   (million(total), f"{sea / total:.0%}", f"{flows.loc[unsafe.map(bool), 'tonnes'].sum() / total:.0%}")):
        column.metric(name, value)
    st.caption(
        f"Weights as reported by the customs of {len(by_year[year])} of the {len(chosen.importers)} importers followed"
        + (f"; not yet from {', '.join(absent)}" if absent else "") + ". Imports of other countries are not included."
        + (" The model does not know the pipelines that avoid Hormuz, to Yanbu and Fujairah, so its tonnes at Hormuz are too high." if chosen.group == "oil" else "")
    )
    for column, side, title in zip(st.columns(2), ("exporter", "importer"), ("Main exporters", "Main importers")):
        table = flows.groupby(side, as_index=False)["tonnes"].sum().nlargest(10, "tonnes")
        table = table.assign(**{side: table[side].map(routes.country_name)}, share=table["tonnes"] / total)
        with column:
            common.show_table(f"{title} of {chosen.name.lower()}", table, f"Tonnes in {year}, to the importers followed.", "comtrade", as_of=f"{year}-12-31",
                              style=table.style.format({"tonnes": "{:,.0f}", "share": "{:.1%}"}), exporter="Exporter", importer="Importer", tonnes="Tonnes", share="Share")
    table = pd.DataFrame({
        "exporter": flows["exporter"].map(routes.country_name), "importer": flows["importer"].map(routes.country_name), "tonnes": flows["tonnes"], "usd": flows["usd"], "note": flows["note"],
        "leaves": [found.leaves if found else "" for found in flows["route"]], "arrives": [found.arrives if found else "" for found in flows["route"]],
        "chokepoints": [", ".join(found.chokepoints) if found else "" for found in flows["route"]],
        "conflicts": [", ".join(dict.fromkeys(name for place in places_ for name in troubled[place])) for places_ in unsafe],
    })
    common.show_table(
        f"All flows of {chosen.name.lower()}, largest first", table,
        f"Tonnes and dollars of {year}. Ports and chokepoints are those of the modelled route. “Not by sea” flows are not drawn. A tiny flow can carry an absurd weight.",
        "comtrade", as_of=f"{year}-12-31", style=table.style.format({"tonnes": "{:,.0f}", "usd": "{:,.0f}"}, na_rep="–"),
        exporter="From", importer="To", tonnes="Tonnes", usd="Dollars", leaves="Leaves at", arrives="Arrives at", chokepoints="Passes", conflicts="Named conflicts on the way", note="Note",
    )
    if len(modelled):
        table = pd.DataFrame({"chokepoint": modelled.index, "tonnes": modelled.values, "share": modelled.values / sea,
                              "conflicts": [", ".join(troubled.get(name, [])) for name in modelled.index]})
        common.show_table(f"Chokepoints on the modelled routes of {chosen.name.lower()}", table, f"Tonnes of {year}; share of what goes by sea here. A flow counts at each place it passes.",
                          "comtrade", as_of=f"{year}-12-31", style=table.style.format({"tonnes": "{:,.0f}", "share": "{:.0%}"}),
                          chokepoint="Chokepoint", tonnes="Tonnes", share="Share", conflicts="Named conflicts")

prices = {price.name: price for price in chosen.prices}
price = prices[st.selectbox("Price series", prices, key=f"price {chosen.id}")]
series = common.query(read.daily, price.source, price.metric, [price.entity])  # newest versions, also of months not yet public in a backtest
if series.empty:
    common.missing("prices for this", price.source)
else:
    monthly = price.metric.startswith("price_month")
    unit = price.metric.split("_usd_per_")[1].replace("mmbtu", "million Btu")
    last = series[price.entity].dropna()
    chart, data = common.lines(series.rename(columns={price.entity: price.name}), f"Dollars per {unit}")
    common.show_chart(price.name, chart, data, f"Newest: {last.iloc[-1]:,.2f} dollars per {unit}, " + (f"the average of {last.index[-1]:%B %Y}." if monthly else f"close of {common.day(last.index[-1])}."),
                      price.source, as_of=last.index[-1])

# the tables behind the map
st.header("Ports, straits and strikes")
if len(cargo):
    columns = ["kind", "place", "country", "main", *(f"{way}_{ship}" for way in ("in", "out", "through") for ship in ("total", *SHIPS)), "change",
               "conflicts", "level", "reports_7d", "usual_7d", "data_warning", "as_of"]
    table = cargo[columns].assign(main=cargo["main"].map(lambda ship: SHIPS[ship][1] if ship else "unknown")).rename(columns={"as_of": "latest_day"})
    numbers = [name for name in columns if name.startswith(("in_", "out_", "through_"))]
    ways = {"in": "In", "out": "Out", "through": "Through"}
    common.show_table(
        "All places on the map", table, "Tonnes per day by type of ship, 28-day average. The level counts news reports of military force near the place against its own past month,"
        " so a long war looks “normal” after some weeks: read it together with the named conflicts.",
        "portwatch", *(["conflicts"] if newest_news is not None else []), as_of=newest,
        style=table.style.format({**dict.fromkeys(numbers, "{:,.0f}"), "change": common.percent, "reports_7d": "{:,.0f}", "usual_7d": "{:,.0f}"}, na_rep="–"),
        kind="Kind", place="Place", country="Country", main="Mostly", change="Against a year ago", conflicts="Named conflicts", level="Level in the news",
        reports_7d="Reports, 7 days", usual_7d="Usual", data_warning="Data warning", latest_day=st.column_config.DateColumn("Data up to"),
        **{f"{way}_{ship}": f"{word}, {'all ships' if ship == 'total' else SHIPS[ship][1].lower()}" for way, word in ways.items() for ship in ("total", *SHIPS)},
    )
if len(strikes):
    common.show_table(
        "Reported strikes, last 7 days", strikes[["place", "reports", "first_day", "last_day", "how", "url", "lat", "lon"]],
        "News reports read by a computer, not confirmed events: places can be wrong, and one strike is reported many times. Reports that name only a country are left out.",
        "conflicts", as_of=newest_news, place="Place", reports="Reports", first_day="From", last_day="To", how="How", lat="Latitude", lon="Longitude",
        url=st.column_config.LinkColumn("Article with most mentions"),
    )
