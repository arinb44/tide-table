"""Any two series, a lag and a date range: together over time, and as a scatter."""

import altair as alt
import pandas as pd
import streamlit as st

from pipeline.analysis import explore, places, read, signals
from pipeline.analysis.lead_lag import MIN_SAMPLES
from pipeline.analysis.stats import rank_correlation
from pipeline.config import load_companies, load_ports
from pipeline.connectors.portwatch import CHOKEPOINTS
from pipeline.connectors.yahoo import BENCHMARK
from pipeline.dashboard import common

PORT, STRAIT, VIEWS, STOCK, EXCESS, SALES, FILING = KINDS = (
    "Ships calling at a port", "Ships through a chokepoint", "Wikipedia page views", "Stock, dividends included",
    "Stock against the market", "US online retail sales", "Company filing",
)
SHIPS = {"container ships": "container", "all ships": "total", "tankers": "tanker", "dry bulk ships": "dry_bulk"}
FIGURES = {"revenue, quarter": "revenue_quarter_usd", "net income, quarter": "net_income_quarter_usd",
           "revenue, 12 months": "revenue_12_months_usd", "inventory": "inventory_usd"}
YEARLY, MONTHLY, LEVEL = "Change against a year earlier", "Change over 4 weeks", "Level"
TICKERS = [company.ticker for company in load_companies()]


def pick(key: str, title: str, kind: str, item: str, change: str) -> tuple[str, str, pd.Series, str]:
    """The controls for one series. Returns its name, unit, values and source."""
    st.markdown(f"**{title}**")
    kind = st.selectbox("What", KINDS, KINDS.index(kind), key=f"{key} what")
    left, right = st.columns(2)
    if kind in (PORT, STRAIT):
        names = places.place_names()
        ids = {names[port.id]: port.id for port in load_ports()} if kind == PORT else {name: name for name in CHOKEPOINTS}
        place = left.selectbox("Where", ids, list(ids).index(item) if item in ids else 0, key=f"{key} {kind}")
        ships = right.selectbox("Ships", SHIPS, key=f"{key} ships")
        daily = common.query(explore.ship_counts, [ids[place]], SHIPS[ships])
        name, unit, source = f"{place}, {ships}", "ships per day, 28-day average", "portwatch"
        values = signals.smooth(daily)[place] if place in daily else pd.Series(dtype=float)
    elif kind == SALES:
        name, unit, source = "US online retail sales", "US dollars per quarter", "census"
        values = _only(common.query(read.daily, source, "ecommerce_sales_quarter_sa_usd", ["US"]))
    else:
        ticker = left.selectbox("Company", TICKERS, TICKERS.index(item) if item in TICKERS else 0, key=f"{key} {kind}")
        if kind == FILING:
            figure = right.selectbox("Figure", FIGURES, key=f"{key} figure")
            name, unit, source = f"{ticker} {figure}", "US dollars", "sec_edgar"
            values = _only(common.query(read.daily, source, FIGURES[figure], [ticker]))
        elif kind == VIEWS:
            titles = next(company.wikipedia_articles for company in load_companies() if company.ticker == ticker)
            views = common.query(read.daily, "wikipedia", "page_views", titles)
            name, unit, source = f"{ticker} page views", "views per day, 28-day average", "wikipedia"
            values = signals.smooth(views).sum(axis=1, skipna=False)
        else:
            prices = common.query(read.daily, "yahoo", "adj_close_usd", [ticker, BENCHMARK])
            name, unit, source = f"{ticker} stock", "US dollars, dividends reinvested", "yahoo"
            values = prices[ticker] if ticker in prices else pd.Series(dtype=float)
            if kind == EXCESS:
                name, unit = f"{ticker} against {BENCHMARK}", f"{ticker} divided by {BENCHMARK}"
                values = values / prices[BENCHMARK] if BENCHMARK in prices else pd.Series(dtype=float)

    reported = kind in (SALES, FILING)
    changes = [YEARLY, LEVEL] if reported else [YEARLY, MONTHLY, LEVEL]
    change = st.selectbox("Show as", changes, changes.index(change) if change in changes else 0, key=f"{key} change {reported}")
    values = values.dropna()
    if change != LEVEL and not values.empty:
        unit = change.lower()
        if reported:
            values = explore.year_on_year(values)
        else:  # weekends have no price: carry Friday's over
            values = values.asfreq("D").ffill(limit=6).pct_change(signals.YEAR if change == YEARLY else 28, fill_method=None).dropna()
    return f"{name} ({unit})", unit, values, source


def _only(table: pd.DataFrame) -> pd.Series:
    return table.iloc[:, 0] if table.shape[1] else pd.Series(dtype=float)


common.start("Explore", "Put any two series side by side, move one in time, and judge for yourself.")
st.caption(common.HISTORY)
left, right = st.columns(2, border=True)
with left:
    x_name, x_unit, x, x_source = pick("x", "First series", PORT, "Los Angeles-Long Beach", YEARLY)
with right:
    y_name, y_unit, y, y_source = pick("y", "Second series", EXCESS, "MATX", MONTHLY)
left, right = st.columns(2)
weeks = left.slider("Weeks between them", 0, 52, 4, help="With 4, each value of the second series is compared with the first series 4 weeks earlier.")
pairs = explore.pair(x, y, weeks * 7)
if pairs.empty:
    st.info("These two series have no dates in common. One of them may not be loaded yet, or the lag is too long.")
    st.stop()
first, last = pairs["date"].iloc[0].date(), pairs["date"].iloc[-1].date()
if first < last:
    first, last = right.slider("Dates of the second series", first, last, (first, last), format="D MMM YYYY")
pairs = pairs[pairs["date"].between(pd.Timestamp(first), pd.Timestamp(last))]
if pairs.empty:
    st.info("No pairs between these dates. Choose a longer range.")
    st.stop()

names = {"x": x_name, "y": y_name}
as_of = pairs["date"].max()
found = rank_correlation(pairs["x"], pairs["y"]) if len(pairs) >= MIN_SAMPLES else {"correlation": None}
one, two = st.columns(2)
one.metric("Pairs compared", len(pairs))
two.metric("Rank correlation", "–" if found["correlation"] is None else f"{found['correlation']:+.2f}")
st.caption(
    "Rank correlation: +1 means they always rise together, -1 that one falls when the other rises, 0 that there is no pattern."
    + (f" Not shown below {MIN_SAMPLES} pairs or when a series never changes." if found["correlation"] is None else "")
    + " Weeks next to each other are alike, so there is far less independent evidence than the number of pairs suggests, and by"
    " trying many combinations you will find a pattern by luck. The data is shown on the date it describes, not the later"
    " date it became public, so this page is exploratory. The Lead-lag tests page handles both."
)

if weeks:
    st.caption(f"In the first chart the first series is moved {weeks} weeks to the right, onto the dates it is compared with.")
for key, unit, source in (("x", x_unit, x_source), ("y", y_unit, y_source)):  # two charts, not two scales in one
    chart, data = common.lines(pairs.set_index("date")[[key]], unit.capitalize(), percent_axis=unit.startswith("change"))
    title = "First series" if key == "x" else "Second series"
    common.show_chart(f"{title}: {names[key]}", chart.properties(height=230), data.assign(series=names[key]), f"Unit: {unit}.", source, as_of=as_of)


def axis(key: str, unit: str) -> dict:
    return {"title": names[key], "scale": alt.Scale(zero=False), "axis": alt.Axis(format="%" if unit.startswith("change") else "~s")}


scatter = alt.Chart(pairs).mark_circle(size=70, opacity=0.55).encode(
    alt.X("x:Q", **axis("x", x_unit)), alt.Y("y:Q", **axis("y", y_unit)),
    tooltip=[alt.Tooltip("date:T"), alt.Tooltip("x:Q", title="first", format=",.3~g"), alt.Tooltip("y:Q", title="second", format=",.3~g")],
).properties(height=380)
common.show_chart("One against the other", scatter, pairs.rename(columns=names), f"{len(pairs)} pairs, the first series {weeks} weeks earlier.",
                  x_source, y_source, as_of=as_of)
