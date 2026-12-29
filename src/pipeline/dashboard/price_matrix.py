"""The price matrix: a likely price range for every stock and industry, and how good such ranges have been."""

import altair as alt
import pandas as pd
import streamlit as st

from pipeline.analysis import forecast
from pipeline.analysis.returns import HORIZONS
from pipeline.config import load_companies
from pipeline.dashboard import common
from pipeline.dashboard.common import day

SOURCES = ("yahoo", "portwatch", "wikipedia", "census", "sec_edgar", "yahoo_futures", "imf_prices", "world_bank_prices")  # of all inputs
STEPS = (0.10, 0.20, 0.40)  # widths of a range, as a share of the price, at which the blue gets stronger
LOCKED = f"{forecast.LOCKED_FROM:%-d %B %Y}"
SCORE_COLUMNS = {
    "separate_samples": "Separate samples", "skill": "Skill", "skill_low": "Skill, from", "skill_high": "Skill, to", "p_corrected": "Corrected p-value",
    "coverage": "Inside the range", "samples": "All samples, overlapping", "first_date": "First forecast", "last_date": "Last forecast",
}
PERCENT = "{:+z.1%}"  # z: never -0.0%
SCORE_FORMAT = {"skill": PERCENT, "skill_low": PERCENT, "skill_high": PERCENT, "coverage": "{:.0%}", "p_corrected": "{:.3f}",
                "first_date": day, "last_date": day}


def amount(value: float, kind: str, digits: int = 2) -> str:
    """Dollars for a stock, points for the index of an industry."""
    return ("$" if kind == "stock" else "") + f"{value:,.{digits}f}"


def cell(row) -> str:
    """The range and its width. The calculated price stands in front where the model is used."""
    if pd.isna(row.low):
        return "No forecast"
    centre, low, high = (amount(value, row.kind, 0 if row.last >= 50 else 2) for value in (row.centre, row.low, row.high))
    return (f"{centre}, " if row.uses_model else "") + f"{low} to {high} · {row.width:.0%}"


def last_price(row) -> str:
    if pd.isna(row.last):
        return "–"
    return amount(row.last, row.kind) + (f" on {day(row.last_date)}" if row.last_date < row.as_of else "")


def shade(width: float) -> str:
    """Three steps of one blue, stronger for a wider range. With its own text colour, or a switch of theme would hide the text."""
    text, *blues = ["#ffffff", "#0e3d7e", "#1757ac", "#2370cd"] if common.is_dark() else ["#1a1a1a", "#cce3fd", "#9dc8f7", "#6aabf1"]
    step = sum(round(width, 2) >= limit for limit in STEPS)  # rounded as it is printed
    return f"background-color: {blues[step - 1]}; color: {text}" if step else ""


def summarise(scores: pd.DataFrame) -> None:
    """One number per horizon for all names together, with what limits it."""
    for column, (horizon, group) in zip(st.columns(len(HORIZONS)), scores[scores["samples"] > 0].groupby("horizon")):
        coverage, skill = group["coverage"], group["skill"]
        column.metric(f"Inside the {horizon}-day range", f"{coverage.mean():.0%}")
        column.caption(
            f"Goal: {forecast.RANGE[1] - forecast.RANGE[0]:.0%}. Single cells: {coverage.min():.0%} to {coverage.max():.0%}."
            f" Skill: {PERCENT.format(skill.min())} to {PERCENT.format(skill.max())}. Separate samples per name: about {group['separate_samples'].median():.0f}."
        )


def choose() -> None:
    """A click in the matrix selects its row, and the horizon if it was on a range."""
    for row, column in st.session_state["matrix"].selection.cells:
        st.session_state["name"] = names[row]
        if column in ranges:
            st.session_state["horizon"] = int(column)


common.start("Price matrix", "Where could each stock and industry stand 5, 20 and 60 trading days ahead, and how good have such ranges been?")
result = common.query(forecast.price_matrix)
forecasts, scores = result["forecasts"], result["scores"]
as_of = forecasts["as_of"].max()
if pd.isna(as_of):
    common.missing("prices", "yahoo")
    st.stop()
companies = {company.ticker: company for company in load_companies()}
industry = {ticker: company.industry for ticker, company in companies.items()}
names = []  # each industry, then its stocks; stocks without an industry come last
for group in sorted(dict.fromkeys(industry.values()), key=lambda group: group is None):
    names += [group] * (group is not None) + [ticker for ticker in industry if industry[ticker] == group]

# The matrix
forecasts["width"] = (forecasts["high"] - forecasts["low"]) / forecasts["last"]
forecasts["range"] = [cell(row) for row in forecasts.itertuples()]
newest = forecasts.drop_duplicates("name").set_index("name").loc[names]
widths, ranges = (forecasts.pivot(index="name", columns="horizon", values=value).loc[names].rename(columns=str) for value in ("width", "range"))
matrix = ranges.reset_index(drop=True)
matrix.insert(0, "name", [f"\u2003{name}" if industry.get(name) else name for name in names])  # stocks are indented below their industry
matrix.insert(1, "last", [last_price(row) for row in newest.itertuples()])
used, cells = int(forecasts["uses_model"].sum()), int(forecasts["low"].notna().sum())
st.markdown("There is no forecast yet." if not cells else
    f"Counted from the close of **{day(as_of)}**. "
    + (f"The model has beaten “no change” in **{used} of {cells} cells** in the backtest before {LOCKED}. Only these start with its calculated price. In the others the centre is the last price."
       if used else
       f"The model has not beaten “no change” in **any of the {cells} cells** in the backtest before {LOCKED}, so the centre of every range is the last price, and the range is the useful part.")
    + " With this little history only a strong pattern could show, so this does not prove that there is none."
)
late = newest[newest["last_date"] < as_of]
modelled = set(forecasts.loc[forecasts["uses_model"], "horizon"])
common.show_table(
    "Likely range by trading days ahead", forecasts.drop(columns="range"),
    "About 8 of 10 outcomes should fall inside a range. The percentage is the width of the range as a share of the last price. The wider it is,"
    f" the stronger the blue, in steps at {STEPS[0]:.0%}, {STEPS[1]:.0%} and {STEPS[2]:.0%}: less is known about that price. It says nothing about up or down."
    " A dividend paid on the way lowers the price by that much. Stocks are in US dollars. Industries are index points, 100 on their first day. Click a cell, then scroll down to “Look closer” for its details.",
    *SOURCES, as_of=as_of, height="content", key="matrix", on_select=choose,
    style=matrix.style.apply(lambda column: [shade(width) for width in widths[column.name]], subset=list(ranges)),
    name=st.column_config.TextColumn("Industry and stocks", pinned=True),
    last=st.column_config.TextColumn("Last price", width=170 if len(late) else None),
    **{str(horizon): st.column_config.TextColumn(f"{horizon} days", width=230 if horizon in modelled else None) for horizon in HORIZONS},
)
if len(late):
    st.warning("Late prices, so these ranges start from an older close: " + ", ".join(f"{row.Index} ({day(row.last_date)})" for row in late.itertuples()) + ".")
for reason, group in forecasts[forecasts["reason"].notna()].groupby("reason"):
    missing = [name if len(days) == len(HORIZONS) else f"{name} ({', '.join(map(str, days))} days)" for name, days in group.groupby("name", sort=False)["horizon"]]
    st.info(f"No forecast for {'any name' if len(group) == len(forecasts) else ', '.join(missing)}. {reason}")

if scores["samples"].any():
    st.subheader("How good these ranges have been")
    summarise(scores)
    st.caption(
        f"From forecasts made for past days with only what was known then, with outcomes before {LOCKED}. Skill: 0% is no better than “no change”,"
        " below 0% is worse. Separate samples do not overlap: they are the real amount of evidence."
    )

# One name
st.header("Look closer")
st.session_state.setdefault("name", next(iter(industry)))
st.session_state.setdefault("horizon", 20)
name = st.selectbox("Stock or industry", names, key="name",
                    format_func=lambda key: f"{key} · {companies[key].wikipedia_articles[0] if key in companies else 'industry'}")
mine = forecasts[forecasts["name"] == name]
unit = "US dollars" if name in companies else "Index points, 100 on the first day"
levels = forecast.with_baskets(common.query(forecast._prices, "adj_close_usd", list(industry)), industry)[name].dropna().tail(250)
levels = levels * newest.at[name, "last"] / levels.iloc[-1] if len(levels) else levels
if levels.notna().any():
    chart, data = common.lines(levels.to_frame(name), unit)
    ahead = mine.dropna(subset=["low"]).assign(date=lambda rows: [as_of + pd.offsets.BDay(horizon) for horizon in rows["horizon"]])
    base = alt.Chart(ahead).encode(alt.X("date:T"), tooltip=[
        alt.Tooltip("horizon:Q", title="trading days ahead"), alt.Tooltip("range:N"), alt.Tooltip("centre:Q", format=",.2f")])
    color = common.palette()[1]
    bars = base.mark_bar(size=7, cornerRadius=3, color=color).encode(alt.Y("low:Q", title=unit), alt.Y2("high:Q"))
    centres = base.mark_point(size=60, filled=True, opacity=1, color=common.GREY, stroke="white", strokeWidth=1.5).encode(alt.Y("centre:Q", title=unit))
    labels = base.mark_text(dy=-9, color=common.GREY).encode(alt.Y("high:Q", title=unit), text="horizon:Q")
    prices = pd.concat([data.assign(series="price"), ahead.melt("date", ["low", "centre", "high"], var_name="series")])
    common.show_chart(
        f"{name}: the last year and the ranges ahead", alt.layer(chart, bars, centres, labels), prices,
        f"Unit: {unit}. Bars: the ranges {', '.join(map(str, HORIZONS))} trading days ahead, on about that date. Dot: the centre."
        + (" Earlier prices are lowered for dividends and splits since then, so they can be below what was traded." if name in companies else ""),
        "yahoo", as_of=newest.at[name, "last_date"])

own = mine.assign(centre=mine["uses_model"].map({True: "the model's price", False: "the last price"}).where(mine["low"].notna()))[["name", "horizon", "range", "centre"]]
own = own.merge(scores[["name", "horizon", *SCORE_COLUMNS]], on=["name", "horizon"])
common.show_table(
    f"{name}: ranges and their backtest", own,
    f"Outcomes before {LOCKED}. Skill compares the model with “no change”: 0% is no better, below 0% is worse. “From” and “to” are the 95% interval,"
    f" before correction for the number of cells. The model is used only if that interval is above zero and the corrected p-value is also below {forecast.ALPHA:.0%}: with"
    " so many cells, some look good by luck. Inside the range: share of outcomes, the goal is 80%.",
    *SOURCES, as_of=as_of, style=own.drop(columns="name").style.format(SCORE_FORMAT, na_rep="–"),
    horizon=st.column_config.NumberColumn("Trading days", pinned=True), range=st.column_config.TextColumn("Range now · width", width=190), centre="Its centre is", **SCORE_COLUMNS,
)

# The range that the page shows, for past days.
shown = result["predictions"].merge(forecasts[["name", "horizon", "uses_model"]], on=["name", "horizon"])
for side in ("low", "high"):
    shown[side] = shown[side].where(shown["uses_model"], shown[f"{side}_unchanged"])
horizon = st.segmented_control("Trading days ahead", HORIZONS, key="horizon", required=True)
past = shown[(shown["name"] == name) & (shown["horizon"] == horizon) & (shown["outcome_date"] < forecast.LOCKED_FROM)].dropna(subset=["actual"])
if past.empty:
    st.info("No past forecast of this kind has an outcome yet, so there is no backtest to draw.")
else:
    blue, orange, _ = common.palette()
    keys = {"title": None, "scale": alt.Scale(domain=["Range given", "What happened"], range=[blue, orange]), "legend": alt.Legend(orient="top", symbolOpacity=1)}
    hover = alt.selection_point(nearest=True, on="pointerover", clear="pointerout", fields=["date"], empty=False)
    base = alt.Chart(past).encode(alt.X("date:T", title="Day of the forecast", axis=alt.Axis(format="%b %Y", labelOverlap=True)))
    band = base.mark_area(opacity=0.3).encode(
        alt.Y("low:Q", title=f"Return over {horizon} trading days", axis=alt.Axis(format="+%")), alt.Y2("high:Q"), alt.Color("key:N", **keys),
    ).transform_calculate(key="'Range given'")
    line = base.mark_line(strokeWidth=1.5).encode(alt.Y("actual:Q"), alt.Color("key:N", **keys)).transform_calculate(key="'What happened'")
    marker = base.mark_rule(color=common.GREY).encode(opacity=alt.condition(hover, alt.value(1), alt.value(0)), tooltip=[
        alt.Tooltip("date:T"), *(alt.Tooltip(f"{key}:Q", format="+.1%", title=title) for key, title in (("low", "range from"), ("high", "to"), ("actual", "happened")))],
    ).add_params(hover)
    common.show_chart(
        f"{name}: {horizon}-day ranges given in the past, and what happened", alt.layer(band, line, marker).properties(height=300),
        past[["name", "horizon", "date", "outcome_date", "predicted", "low", "high", "actual"]],
        "Unit: percent, dividends included. Neighbouring days share most of their return, so a long stretch outside the range is one miss, not many.",
        "yahoo", as_of=past["outcome_date"].max())

# Days that had no part in building the model
st.header("The untouched period")
st.markdown(f"The days from {LOCKED} on had no part in choosing the method, so they are the fairest check of it."
            " Each forecast still learns from the days before it."
            " The period is still short, so chance plays a large part. Stocks move together, so the cells are not separate pieces of evidence.")
locked = forecast.score(result["predictions"], locked=True)[["name", "horizon", *SCORE_COLUMNS]]
if locked.empty:
    st.info(f"No result yet. No forecast made from {LOCKED} on has reached its outcome. Results appear here once newer prices are loaded.")
else:
    summarise(locked)
    common.show_table(
        f"Every cell from {LOCKED}", locked,
        "Skill is that of the model, also where the matrix shows “no change”. It has no interval while there are too few separate samples,"
        " and p-values are corrected only for the cells that have one. These results never decide whether the matrix uses the model.",
        *SOURCES, as_of=as_of, style=locked.style.format(SCORE_FORMAT, na_rep="–"),
        name=st.column_config.TextColumn("Name", pinned=True), horizon="Trading days", **SCORE_COLUMNS,
    )

with st.expander("How this was done, and its limits"):
    st.markdown("\n".join(f"- {note}" for note in result["notes"]))
