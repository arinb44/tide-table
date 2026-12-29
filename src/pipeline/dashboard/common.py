"""What every page uses: reading the database, and showing charts and tables the same way."""

from datetime import date
from types import FunctionType

import altair as alt
import pandas as pd
import psycopg
import streamlit as st

from pipeline.connectors import _disruptions, _gdelt, portwatch
from pipeline.db import connect

GREY = "#808080"  # readable on both backgrounds; for the series that is only there to compare with
CREDIT = {
    "yahoo": "Source: Yahoo Finance",
    "sec_edgar": "Source: SEC EDGAR",
    "wikipedia": "Source: Wikimedia page views",
    "census": "Source: US Census Bureau",
    "yahoo_futures": "Source: Yahoo Finance",
    "imf_prices": "Source: IMF Primary Commodity Prices",
    "world_bank_prices": "Source: World Bank Commodity Price Data (The Pink Sheet), CC BY 4.0",
    "comtrade": "Source: UN Comtrade Database",
    "portwatch": portwatch.ATTRIBUTION,
    "portwatch_ports": portwatch.ATTRIBUTION,
    "disruptions": _disruptions.ATTRIBUTION,
    "conflicts": _gdelt.ATTRIBUTION.removesuffix("."),
}
PAUSE = (
    "The IMF announced that PortWatch updates pause from early 2027 while it changes its ship-data provider."
    " From then on its newest day stops moving and its jobs fail with “no rows from …”."
    " That is the source, not a fault here. Everything already stored stays usable."
)
HISTORY = (
    "Past values are shown as revised up to today, so they can differ from what was known at the time."
    " Only the lead-lag tests look at when each value was published."
)
PERIODS = {"1 year": 1, "3 years": 3, "All since 2019": 20}


def _name(function) -> str:
    return f"{function.__module__}.{function.__qualname__}"


@st.cache_data(ttl=600, show_spinner="Reading the database …", hash_funcs={FunctionType: _name})
def query(function, *args):
    """Run one function of pipeline.analysis with a connection. Answers are kept for 10 minutes."""
    with connect() as conn:
        return function(conn, *args)


def start(title: str, question: str) -> None:
    """The page's heading. Stops with instructions if there is no data to show."""
    st.title(title)
    st.markdown(question)
    try:
        with connect() as conn:
            has_data = conn.execute("SELECT EXISTS (SELECT FROM observations)").fetchone()[0]
            conn.execute("SELECT FROM jobs, disruptions LIMIT 0")
    except (RuntimeError, psycopg.OperationalError):
        stop("No connection to the database.", "cp .env.example .env\ndocker compose up -d --wait")
    except psycopg.errors.UndefinedTable:
        stop("The database has no tables yet.", "uv run pipeline migrate\nuv run pipeline ingest --all")
    if not has_data:
        stop("The database is empty. Load the data first, which takes some minutes:",
             "uv run pipeline ingest --all\nuv run pipeline disruptions\nuv run pipeline conflicts")


def stop(message: str, commands: str) -> None:
    st.info(message)
    st.code(commands, language="bash")
    st.stop()


def missing(what: str, source: str) -> None:
    st.info(f"No {what} stored yet. Load it with: `uv run pipeline ingest {source}`")


def show_chart(title: str, chart: alt.Chart, data: pd.DataFrame, caption: str, *sources: str, as_of) -> None:
    """A chart with its heading, unit, date and source, and its data as CSV."""
    st.markdown(f"**{title}**")
    st.altair_chart(chart, width="stretch")
    _footer(title, data, caption, sources, as_of)


def show_table(title: str, data: pd.DataFrame, caption: str, *sources: str, as_of, style=None, height="auto", key=None, on_select="ignore", **columns) -> None:
    """A table with its heading, date and source, and its data as CSV. `style` is what to show instead of the raw data.

    `on_select` is called when a cell is clicked, which is then in st.session_state[key].selection.cells.
    """
    st.markdown(f"**{title}**")
    st.dataframe(data if style is None else style, hide_index=True, width="stretch", height=height, column_config=columns,
                 key=key, on_select=on_select, selection_mode="single-cell")
    _footer(title, data, caption, sources, as_of)


def _footer(title: str, data: pd.DataFrame, caption: str, sources: tuple[str, ...], as_of) -> None:
    text, button = st.columns([5, 1], vertical_alignment="top")
    credits = ". ".join(dict.fromkeys(CREDIT[source] for source in sources))
    text.caption(" ".join(filter(None, [caption, f"Data up to {day(as_of)}.", credits])))
    name = "".join(letter if letter.isalnum() else "_" for letter in title.lower())
    button.download_button("CSV", data.to_csv(index=False), f"{name}.csv", "text/csv", key=f"csv {title}",
                           icon=":material/download:", help=f"Download the data of “{title}”")


def day(value) -> str:
    return "unknown" if value is None or pd.isna(value) else f"{pd.Timestamp(value):%-d %b %Y}"


def percent(value: float) -> str:
    return "–" if pd.isna(value) else f"{value:+.0%}"


def since(period: str, newest: pd.Timestamp) -> pd.Timestamp:
    return newest - pd.DateOffset(years=PERIODS[period])


def lines(table: pd.DataFrame, unit: str, *, compare: str | None = None, percent_axis: bool = False, zero: bool = False) -> tuple[alt.Chart, pd.DataFrame]:
    """A line chart of a table with one row per date and one column per line, and its data.

    The line named `compare` is drawn grey, because it is only there to compare with.
    Moving the pointer shows every line's value on that date.
    """
    table = table.dropna(how="all").rename_axis("date")
    names = list(table.columns)
    long = table.reset_index().melt("date", var_name="line", value_name="value")  # a missing value stays, and breaks the line
    # Fixed column names: Vega reads a name such as "Nike, Inc." as a path.
    wide = table.set_axis([f"v{i}" for i in range(len(names))], axis=1).reset_index()
    shape = ".1%" if percent_axis else ",.2f"

    color = alt.Color("line:N", title=None, sort=names, legend=alt.Legend(orient="top") if len(names) > 1 else None)
    if compare:
        others = iter(palette())
        color = color.scale(domain=names, range=[GREY if name == compare else next(others) for name in names])
    hover = alt.selection_point(nearest=True, on="pointerover", clear="pointerout", fields=["date"], empty=False)
    x = alt.X("date:T", title=None, axis=alt.Axis(format="%b %Y", labelOverlap=True))
    drawn = alt.Chart(long).mark_line(strokeWidth=2).encode(
        x, alt.Y("value:Q", title=unit, scale=alt.Scale(zero=zero), axis=alt.Axis(format="%" if percent_axis else "~s")), color)
    marker = alt.Chart(wide).mark_rule(color=GREY).encode(
        x, opacity=alt.condition(hover, alt.value(1), alt.value(0)),
        tooltip=[alt.Tooltip("date:T"), *(alt.Tooltip(f"v{i}:Q", title=name, format=shape) for i, name in enumerate(names))],
    ).add_params(hover)
    return alt.layer(drawn, marker).properties(height=300), long.dropna().rename(columns={"line": "series"})


def is_dark() -> bool:
    return st.context.theme.type == "dark"


def palette() -> list[str]:
    """The chart colours of .streamlit/config.toml, for charts that must name them."""
    return ["#338ced", "#e76624", "#00a888"] if is_dark() else ["#257de0", "#f47230", "#00b894"]


def show_warnings(warnings: list) -> None:
    """Known problems of the ship data, each with its source."""
    for warning in warnings:
        until = "" if warning.end == warning.start else f" to {day(warning.end)}" if warning.end else " onwards"
        where = "all places" if warning.places == ["all"] else ", ".join(warning.places)
        st.markdown(f"- **{where}**, {day(warning.start)}{until}: {warning.note} ([{warning.document}]({warning.url}))")


def is_paused(newest: pd.Timestamp | None, oldest_allowed: int) -> bool:
    """PortWatch is late and the announced pause has begun, which explains it."""
    late = newest is None or (pd.Timestamp(date.today()) - newest).days > oldest_allowed
    return late and date.today() >= date(2027, 1, 1)
