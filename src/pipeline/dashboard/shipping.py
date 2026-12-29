"""The shipping network: what is unusual now, on a map, with disruptions as context."""

from datetime import date, timedelta

import pandas as pd
import pydeck as pdk
import streamlit as st

from pipeline.analysis import explore, places, read, signals
from pipeline.connectors import portwatch
from pipeline.dashboard import common
from pipeline.dashboard.common import percent

SHIPS = {"All ships": "total", "Container ships": "container", "Tankers": "tanker", "Dry bulk": "dry_bulk",
         "General cargo": "general_cargo", "Car carriers (ro-ro)": "roro"}
ORDER = [explore.SLOWED, explore.UP, explore.NORMAL, explore.UNKNOWN]


def map_of(table: pd.DataFrame) -> pdk.Deck:
    """One sign per place. The shape says the same as the colour."""
    blue, orange, _ = common.palette()
    colors = {explore.SLOWED: orange, explore.UP: blue, explore.NORMAL: common.GREY, explore.UNKNOWN: common.GREY}
    points = pd.DataFrame({
        "lat": table["lat"], "lon": table["lon"], "place": table["place"], "state": table["state"],
        "sign": table["state"].str[0], "size": [26 if state in ORDER[:2] else 15 for state in table["state"]],
        "color": [[int(colors[state][i:i + 2], 16) for i in (1, 3, 5)] for state in table["state"]],
        "text": [f"{percent(change)} against a year ago" for change in table["change_1_year"]],
    })
    layer = pdk.Layer("TextLayer", points, get_position="[lon, lat]", get_text="sign", get_color="color", get_size="size",
                      character_set=pdk.types.String("".join(state[0] for state in ORDER)), pickable=True)
    return pdk.Deck(layers=[layer], initial_view_state=pdk.ViewState(latitude=20, longitude=0, zoom=0.7),
                    map_style=None, tooltip={"text": "{place}\n{state}\n{text}"})


common.start("Shipping network", "Which chokepoints and ports are unusual now?")
st.caption(common.HISTORY)
left, right = st.columns(2)
ship_label = left.selectbox("Ships to count", SHIPS)
period = right.segmented_control("Period of the charts", list(common.PERIODS), default="3 years", required=True)
names = places.place_names()
counts = common.query(explore.ship_counts, list(names), SHIPS[ship_label])
now = explore.traffic_now(counts) if len(counts) else counts
if now.empty:
    common.missing("ship counts", "portwatch` and `uv run pipeline ingest portwatch_ports")
    st.stop()

newest = now["as_of"].max()
if common.is_paused(newest, portwatch.LATEST.days):
    st.info(common.PAUSE)
where = places.coordinates()
spot = {name: where[place] for place, name in names.items()}
now["kind"] = ["Chokepoint" if place in portwatch.CHOKEPOINTS else "Port" for place in now["place"]]
now["lat"], now["lon"] = zip(*now["place"].map(spot))
ids_of = {place: [key for key, name in names.items() if name == place] for place in now["place"]}
recent = newest.date() - timedelta(days=signals.WINDOW)
now["data_warning"] = [
    " ".join(warning.note for warning in places.warnings_for(ids_of[place], recent, newest.date())) for place in now["place"]
]
now["order"] = now["state"].map(ORDER.index)
now = now.assign(size=-now["change_1_year"].abs()).sort_values(["order", "size"], ignore_index=True).drop(columns=["order", "size"])

for column, state in zip(st.columns(4), ORDER):
    column.metric(state, int((now["state"] == state).sum()))
st.caption(
    "Each place's newest 28-day average against the same weeks a year earlier. “Slowed” and “up” mean outside the place's own"
    " usual range (8 of 10 weeks in the 3 years before last year) and at least 10%. “Cannot compare” means too few ships or a gap in the data."
    " A place that has been quiet for over a year looks normal here, so check the 3-year column too."
)
middle = now["change_1_year"].median()
if abs(middle) >= 0.05:
    st.warning(
        f"The middle place of all {len(now)} is at {percent(middle)} against a year ago. When most places move the same way at once, the"
        " cause can be the world's trade, but also the tracking of ships. Compare a place with the others before reading much into it."
    )
if signals.near_lunar_new_year([newest], 0)[0]:
    st.warning("The Lunar New Year falls in these weeks this year or last year. Its date moves, so changes now can mislead.")

st.pydeck_chart(map_of(now), height=430)
st.caption(f"▼ slowed, ▲ up, ● normal, ○ cannot compare. Unit: change in ships per day. Data up to {common.day(newest)}."
           f" {portwatch.ATTRIBUTION}. The map's data is the table below.")

shown = now[["kind", "place", "state", "ships_per_day", "change_1_year", "usual_low", "usual_high", "change_3_years", "data_warning"]]
percents = ["change_1_year", "usual_low", "usual_high", "change_3_years"]
common.show_table(
    "All places, most unusual first", now, f"Unit: ships per day, 28-day average, {ship_label.lower()}.",
    "portwatch", as_of=newest, style=shown.style.format({"ships_per_day": "{:.1f}", **dict.fromkeys(percents, percent)}, na_rep="–"),
    kind="Kind", place="Place", state="Traffic now", ships_per_day="Ships per day", change_1_year="Against a year ago",
    usual_low="Usual, from", usual_high="Usual, to", change_3_years="Against 3 years ago", data_warning="Data warning",
)

st.header("Look closer")
place = st.selectbox("Place", list(now["place"]))
average = signals.smooth(counts[[place]])[place]
both = pd.DataFrame({"Now": average, "Same weeks a year earlier": average.shift(signals.YEAR)})
both = both[both.index >= common.since(period, newest)]
chart, data = common.lines(both, "Ships per day, 28-day average", compare="Same weeks a year earlier", zero=True)
common.show_chart(f"{place}: {ship_label.lower()}", chart, data, "Unit: ships per day.", "portwatch",
                  as_of=now.set_index("place")["as_of"][place])
problems = places.warnings_for(ids_of[place], common.since(period, newest).date(), newest.date())
if problems:
    st.markdown("**Known data problems here**")
    common.show_warnings(problems)

st.header("Disruptions")
events = common.query(read.disruptions)
if events.empty:
    st.info("No disruptions stored yet. Load them with: `uv run pipeline disruptions`")
else:
    only_here = st.toggle(f"Only events that touch {place}", value=False)
    followed = events["places"].map(lambda touched: list(dict.fromkeys(names[key] for key in touched if key in names)))
    events = events.assign(places=followed)[followed.map(bool)]
    if only_here:
        events = events[events["places"].map(lambda touched: place in touched)]
    # A missing end means the IMF lists it as still going on.
    going_on = events["end_date"].isna() | (events["end_date"] >= date.today())
    events = events.assign(status=going_on.map({True: "going on", False: "over"}), places=events["places"].map(", ".join))
    common.show_table(
        "Events at the places followed here", events[["name", "kind", "status", "start_date", "end_date", "places"]],
        "Context only. The IMF often adds an event weeks later, so this list does not show what was known at the time.",
        "disruptions", as_of=events["first_seen"].max(),
        name="Event", kind="Kind", status="Status", start_date="From", end_date="To", places="Places",
    )
