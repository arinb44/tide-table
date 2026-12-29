"""What the lead-lag tests show, including that most show nothing."""

import altair as alt
import streamlit as st

from pipeline.analysis import lead_lag
from pipeline.dashboard import common

ABOUT = {
    "strict": "Strict: only what was public on each date. This is the only mode that can support a claim. Its shipping history"
              " starts on 15 November 2023, or 31 December 2024 for container ships, so samples are short.",
    "exploratory": "Exploratory: pretends PortWatch had already been published since 2019. Nobody could have had this data"
                   " then, so nothing here is evidence that ships lead stocks.",
}
SOURCES = {"Linked": "portwatch", "Wikipedia": "wikipedia", "US": "census"}  # by the first word of a signal

common.start("Lead-lag tests", "Is a change in ships, page views or online sales followed by a stock doing better or worse than the market?")
results, points = common.query(lead_lag.lead_lag)
if results.empty:
    common.missing("prices, or no signals,", "--all")
    st.stop()
summary = lead_lag.summary(results).set_index("mode")

mode = st.segmented_control("Mode", list(ABOUT), default="strict", required=True, format_func=str.capitalize)
(st.info if mode == "strict" else st.warning)(ABOUT[mode])
if mode not in summary.index:
    st.info("No tests in this mode: its data is not loaded yet.")
    st.stop()
numbers = summary.loc[mode]
found, confirmed = numbers["found_after_correction"], numbers["confirmed_in_hold_out"]
st.subheader(
    f"No lead found in {numbers['tested']} {mode} tests" if not found
    else f"{found} of {numbers['tested']} {mode} tests found something, {confirmed} held up in later data"
)
for column, label, value in zip(st.columns(4), (
    "Tests run", "Not run, too few samples", "Below 5% before correction", "Left after correction",
), (numbers["tested"], numbers["too_few_samples"], numbers["raw_p_below_5_percent"], found)):
    column.metric(label, value)
st.markdown(
    f"- With {numbers['tested']} tests, about {numbers['expected_by_luck']:.0f} would fall below 5% by luck alone. That is why they are corrected.\n"
    "- **p-value**: how often pure luck would give a correlation at least this strong. Small means luck is an unlikely explanation.\n"
    "- **Correlation**: +1 means higher signals were always followed by better returns, 0 means no pattern.\n"
    "- Finding nothing does not prove there is nothing: with this little history, only a strong lead would show."
)
tests = results[results["mode"] == mode].drop(columns="mode")
as_of = tests["last_date"].max()

left, right = st.columns(2)
signal = left.selectbox("Signal", tests["signal"].unique())
horizon = right.segmented_control("Return over how many trading days", sorted(tests["horizon_days"].unique()), default=5, required=True)
chosen = tests[(tests["signal"] == signal) & (tests["horizon_days"] == horizon)]
source = SOURCES[signal.split()[0]]
drawn = chosen.dropna(subset="correlation")
if drawn.empty:
    st.info(f"Each of these tests has fewer than {lead_lag.MIN_SAMPLES} samples (at most {chosen['samples'].max()}), so no statistic is shown."
            " Try a shorter horizon.")
else:
    base = alt.Chart(drawn).encode(alt.Y("ticker:N", title=None, sort=list(drawn["ticker"])), tooltip=[
        "ticker", alt.Tooltip("correlation", format="+.2f"), alt.Tooltip("low", format="+.2f"), alt.Tooltip("high", format="+.2f"),
        "samples", alt.Tooltip("p_corrected", format=".2f", title="corrected p-value")])
    zero = alt.Chart(drawn.head(1)).mark_rule(color=common.GREY, strokeDash=[6, 4], strokeWidth=1.5).encode(x=alt.datum(0))
    dots = base.mark_circle(size=110).encode(alt.X("correlation:Q", title="Rank correlation", scale=alt.Scale(domain=[-1, 1]), axis=alt.Axis(values=[-1, -0.5, 0, 0.5, 1])))
    ranges = base.mark_rule(strokeWidth=2, color=common.palette()[0]).encode(alt.X("low:Q"), x2="high:Q")
    counts = base.mark_text(align="right", color=common.GREY).encode(x=alt.value("width"), text=alt.Text("label:N")).transform_calculate(label="'n = ' + datum.samples")
    common.show_chart(
        f"{signal}: correlation with the return over the next {horizon} trading days ({mode})",
        (zero + ranges + dots + counts).properties(height=60 + 30 * len(drawn)), drawn,
        "Unit: correlation from -1 to +1. Dot: the result. Line: the range that would contain the true value 95 times in 100, before"
        " correction. A line that crosses zero fits with no lead at all. n: number of samples.",
        source, "yahoo", as_of=chosen["last_date"].max())

shape = {"correlation": "{:+.2f}", "low": "{:+.2f}", "high": "{:+.2f}", "p_value": "{:.3f}", "p_corrected": "{:.2f}",
         "held_out_correlation": "{:+.2f}", "held_out_p_value": "{:.3f}"}
first_columns = ["signal", "ticker", "horizon_days", "samples", "correlation", "p_corrected", "verdict", "p_value"]
ordered = tests.sort_values(["p_corrected", "p_value"], ignore_index=True)
ordered = ordered[first_columns + [column for column in ordered if column not in first_columns]]
common.show_table(
    f"Every {mode} test", ordered,
    f"The latest {lead_lag.HELD_OUT:.0%} of each test's samples are held out and only used to check what the earlier part found.",
    *SOURCES.values(), "yahoo", as_of=as_of, style=ordered.style.format(shape, na_rep="–"),
    signal="Signal", ticker="Company", horizon_days="Trading days", samples="Samples", correlation="Correlation", low="Range, from", high="Range, to",
    p_value="p-value", p_corrected="Corrected p-value", held_out_samples="Held-out samples", held_out_correlation="Held-out correlation",
    held_out_p_value="Held-out p-value", first_date="First date", last_date="Last date", verdict="Verdict",
)

st.header("The samples behind one test")
ticker = st.selectbox("Company", chosen["ticker"])
test = points[(points["mode"] == mode) & (points["signal"] == signal) & (points["horizon"] == horizon) & (points["ticker"] == ticker)]
test = test.assign(used=test["held_out"].map({True: "held out", False: "tested"}))
blue, orange, _ = common.palette()
part = {"scale": alt.Scale(domain=["tested", "held out"], range=[blue, orange]), "title": None, "legend": alt.Legend(orient="top")}
scatter = alt.Chart(test).mark_point(size=60, filled=True, opacity=0.7).encode(
    alt.X("change:Q", title="Signal: change against a year earlier", axis=alt.Axis(format="+%")),
    alt.Y("excess_return:Q", title=f"Return minus {lead_lag.yahoo.BENCHMARK}", axis=alt.Axis(format="+%")),
    alt.Color("used:N", **part), alt.Shape("used:N", scale=alt.Scale(domain=["tested", "held out"], range=["circle", "triangle-up"]), title=None),
    tooltip=[alt.Tooltip("date:T", title="signal date"), alt.Tooltip("change:Q", format="+.1%"), alt.Tooltip("excess_return:Q", format="+.1%"), "used"],
).properties(height=360)
common.show_chart(f"{ticker}: {signal.lower()} and the return over the next {horizon} trading days ({mode})", scatter,
                  test.drop(columns="used"), f"Unit: percent. {len(test)} samples that do not overlap.", source, "yahoo", as_of=chosen["last_date"].max())

with st.expander("How this was done, and its limits", expanded=True):
    st.markdown("\n".join(f"- {note}" for note in lead_lag.NOTES))
