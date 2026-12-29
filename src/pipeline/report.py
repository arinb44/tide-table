"""The findings report: a dated Markdown file, computed from the database.

    uv run pipeline report

Every number is read or calculated when the report is written, and every conclusion is chosen by
the results. So the text stays true when the data changes: it says "no lead was found" only if none was.
"""

import math
from datetime import UTC, date, datetime
from pathlib import Path
from statistics import NormalDist

import pandas as pd
import psycopg

from pipeline.analysis import explore, lead_lag, places, read, signals
from pipeline.config import load_warnings
from pipeline.connectors import portwatch
from pipeline.db import ROOT

STRONGEST = 5  # rows shown per mode, or more if more tests passed the correction
FOUND = (lead_lag.UNCHECKED, lead_lag.FAILED, lead_lag.CONFIRMED)
OPENED, SPLIT = (portwatch._public_since("Suez Canal", f"transits_{ships}") for ships in ("total", "container"))
WHAT = {
    "strict": "Only what was public on each date. This is the only mode that can support a claim.",
    "exploratory": f"This pretends that PortWatch, which opened on {OPENED}, had already been published since 2019."
                   " Nobody could have had that data then, so **nothing in this section is evidence of a lead**, whatever its p-value.",
}
CREDIT = {
    "yahoo": "Stock prices: Yahoo Finance",
    "sec_edgar": "Company filings: SEC EDGAR",
    "wikipedia": "Page views: Wikimedia",
    "census": "Online retail sales: US Census Bureau",
    "yahoo_futures": "Oil, gas and copper futures: Yahoo Finance",
    "imf_prices": "Monthly commodity prices: IMF Primary Commodity Prices",
    "world_bank_prices": "Monthly urea and potash prices: World Bank Commodity Price Data (The Pink Sheet), CC BY 4.0",
    "comtrade": "Trade between countries: UN Comtrade Database (comtradeplus.un.org)",
    "keepa": "Amazon sales ranks: Keepa",
    "portwatch": f"Ships at straits and canals: {portwatch.ATTRIBUTION}",
    "portwatch_ports": f"Ships at ports: {portwatch.ATTRIBUTION}",
}
EMPTY = "**The database is empty, so nothing was tested.**"
LOAD = "```bash\nuv run pipeline migrate\nuv run pipeline ingest --all\nuv run pipeline disruptions\n```"


def write(conn: psycopg.Connection, path: Path | None = None) -> Path:
    """Write the report and return where it is. A report of the same day is replaced, but not by an empty one."""
    today = datetime.now(UTC).date()
    text = render(conn, today)
    path = path or ROOT / "docs" / "reports" / f"{today}.md"
    if EMPTY in text and path.exists():
        raise RuntimeError(f"The database is empty, so {path} was left as it is. Load the data first: uv run pipeline ingest --all")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def render(conn: psycopg.Connection, today: date) -> str:
    title = f"# Findings report, {today}\n"
    data = _data(conn)
    if data.empty:
        return f"{title}\n{EMPTY} Load the data, then run the report again:\n\n{LOAD}\n"
    results, traffic = lead_lag.report(conn), _traffic(conn)
    summary = {row["mode"]: row for row in results["summary"]}
    tests = pd.DataFrame(results["tests"], columns=[*lead_lag.RESULT_COLUMNS, "verdict"])
    return "\n".join([
        title,
        "Written by `uv run pipeline report` from the database. For research and learning only: nothing here is advice to buy or sell.\n",
        "## The answer\n",
        *(f"- **{mode.capitalize()} tests:** {answer(mode, summary.get(mode), tests)}" for mode in WHAT),
        *(f"- **Shipping now, {label.lower()}:** {_number(now, explore.SLOWED)} of {len(now)} places have slowed and"
          f" {_number(now, explore.UP)} are up. Part of that can be the tracking of ships (see \"Shipping now\")." for label, now in list(traffic.items())[:1]),
        "",
        METHOD,
        _data_section(conn, data),
        *(_mode_section(mode, summary.get(mode), tests[tests["mode"] == mode]) for mode in WHAT),
        _detectable_section(tests),
        _shipping_section(traffic),
        _limits_section(results["notes"]),
        _sources_section(data),
        REPRODUCE,
    ])


METHOD = f"""## What was tested, and why

The idea: ships carry goods weeks before those goods are sold, and people look up a brand before they buy from it. If
that shows in public data before it shows in a share price, a change in ships, page views or online sales would be
followed by the stock doing better or worse than the market. That is called a *lead*. Each test asks for one signal,
one company and one horizon.

- **Signal**: ships and page views are the newest 28-day average against the same weeks a year earlier. Online sales are the
  newest quarter against the same quarter a year earlier. Ships are counted at the ports and straits that each
  company's documents point to (`config/exposure.toml`).
- **Horizon**: the return over the next {', '.join(map(str, lead_lag.HORIZONS[:-1]))} or {lead_lag.HORIZONS[-1]} trading days, minus the return of SPY, a fund that follows the US market.
- **Correlation**: +1 means a higher signal always came with a better return, -1 always with a worse one, 0 means no pattern.
- **Raw p-value**: how often pure luck would give a correlation at least this strong. Below 0.05 is the usual line.
- **Corrected p-value**: the same after allowing for the number of tests. Run 100 tests on pure noise and about 5 fall
  below 0.05, so the raw value alone proves nothing.
- **Hold-out**: the latest {lead_lag.HELD_OUT:.0%} of each test's samples, set aside to check whatever the earlier part finds.
- **Fewer than {lead_lag.MIN_SAMPLES} samples**: the test is refused, because its result would mean too little.
"""

REPRODUCE = """## How to reproduce

```bash
uv run pipeline status
uv run pipeline report
```

The first command shows what is stored, the second writes this file again. With the same data the numbers are the same.
After a new `uv run pipeline ingest --all` they can change, because sources add days and revise old ones. The tests are in
`src/pipeline/analysis/lead_lag.py`, and the dashboard page "Lead-lag tests" shows every one of them.
"""


def answer(mode: str, numbers: dict | None, tests: pd.DataFrame) -> str:
    """One paragraph for one mode, chosen by its results."""
    if numbers is None:
        return "no test was possible, because the prices or the signals are not loaded."
    tested, found = numbers["tested"], numbers["found_after_correction"]
    if not tested:
        return f"no test was run. All {numbers['planned']} planned tests had fewer than {lead_lag.MIN_SAMPLES} samples."
    if not found:
        middle = tests.loc[(tests["mode"] == mode) & tests["p_value"].notna(), "samples"].median()
        return (
            f"no lead was found that stands out from chance, in {_count(tested, 'test')}. This does not show that there is no lead."
            f" In at least half of these tests a correlation weaker than about {smallest_visible(middle, lead_lag.ALPHA):.2f} would not have been"
            " noticed even before the correction (see \"What this could and could not detect\")."
            + (" A result in this mode would not have been evidence anyway." if mode == "exploratory" else "")
        )
    passed = tests[(tests["mode"] == mode) & tests["verdict"].isin(FOUND)].sort_values("p_value")
    names = "; ".join(f"{row.signal}, {row.ticker}, {row.horizon_days} trading days ({row.verdict})" for row in passed.itertuples())
    text = f"{found} of {_count(tested, 'test')} still stood out after the correction: {names}. "
    if mode == "exploratory":
        return text + "This is not evidence of a lead, because the ship data was not public on those dates."
    unchecked = int((passed["verdict"] == lead_lag.UNCHECKED).sum())
    return text + (f"{unchecked} of them could not be checked yet, because too few later samples exist. " if unchecked else "") + (
        f"{numbers['confirmed_in_hold_out']} of them held up in the later data that was set aside. A result that held up is worth testing again on"
        " new data. It is not proof, and the limits below still apply."
    )


def _mode_section(mode: str, numbers: dict | None, tests: pd.DataFrame) -> str:
    lines = [f"## {mode.capitalize()} result\n", WHAT[mode], ""]
    if numbers is None:
        return "\n".join([*lines, "No test was possible: the data for this mode is not loaded.\n"])
    tested, raw, found = numbers["tested"], numbers["raw_p_below_5_percent"], numbers["found_after_correction"]
    lines.append(_table(["Tests", "Number"], [
        ["Planned", numbers["planned"]],
        [f"Refused, fewer than {lead_lag.MIN_SAMPLES} samples", numbers["too_few_samples"]],
        ["Computed", tested],
        ["Raw p-value below 0.05", raw],
        ["Expected below 0.05 by luck alone", numbers["expected_by_luck"]],
        ["Left after the correction", found],
        ["Of those, also held up in the hold-out", numbers["confirmed_in_hold_out"]],
    ]))
    if not tested:
        return "\n".join(lines)
    more = raw > numbers["expected_by_luck"]
    lines.append(
        f"{raw} raw p-value{' below 0.05 is' if raw == 1 else 's below 0.05 are'} {'more than' if more else 'no more than'} the {numbers['expected_by_luck']} that luck gives on average."
        + (" That alone means little. The tests share companies, ports and dates, so lucky results come in groups. The corrected"
           " p-values are the ones to read." if more else "") + "\n")
    shown = tests.dropna(subset="p_value").sort_values("p_value").head(max(STRONGEST, found))
    lines.append(f"### The strongest {len(shown)} of {tested}\n")
    lines.append(
        f"Some test always comes first, also among {tested} tests of pure noise. "
        + (f"The {found} with a corrected p-value below 0.05 passed. Any other row is there for comparison only."
           if found else "None of these passed the correction, so none is a finding or a near miss. They are listed so you can check them.")
        + " The hold-out can only confirm a result that passed. It is not a second chance for one that did not.\n")
    lines.append(_table(
        ["Signal", "Company", "Trading days", "Samples", "Correlation", "Raw p", "Corrected p", "Hold-out", "Signal dates", "Verdict"],
        [[
            row.signal, row.ticker, row.horizon_days, row.samples, f"{row.correlation:+.2f}", _p(row.p_value), _p(row.p_corrected),
            f"too few samples ({row.held_out_samples})" if pd.isna(row.held_out_p_value)
            else f"{row.held_out_correlation:+.2f}, p {_p(row.held_out_p_value)}, {row.held_out_samples} samples",
            f"{row.first_date} to {row.last_date}", row.verdict,
        ] for row in shown.itertuples()]))
    return "\n".join(lines)


def smallest_visible(samples: int, p_value: float) -> float:
    """The weakest correlation whose p-value is still below this one: stats.rank_correlation turned around."""
    return math.tanh(NormalDist().inv_cdf(1 - p_value / 2) * math.sqrt(1.06 / (samples - 3)))


def _detectable_section(tests: pd.DataFrame) -> str:
    computed = int(tests["p_value"].notna().sum())
    if not computed:
        return "## What this could and could not detect\n\nNothing: no test had enough samples.\n"
    rows = []
    for mode in WHAT:
        for (signal, horizon), group in tests[tests["mode"] == mode].groupby(["signal", "horizon_days"], sort=False):
            ran = group.loc[group["p_value"].notna(), "samples"]
            rows.append([
                mode, signal, horizon, len(group), len(group) - len(ran), _range(group["samples"].min(), group["samples"].max()),
                *(_range(*(f"{smallest_visible(n, p):.2f}" for n in (ran.max(), ran.min()))) if len(ran) else "-"
                  for p in (lead_lag.ALPHA, lead_lag.ALPHA / computed)),
                group["first_date"].min(),
            ])
    return "\n".join([
        "## What this could and could not detect\n",
        "Few samples can only show a strong pattern. \"Needed\" is the weakest correlation, in either direction, that would have"
        " counted: first for a raw p-value below 0.05, then for a result that has to pass the correction for all"
        f" {computed} computed tests by itself. The lower number is for the test with the most samples. A real lead of exactly the needed"
        " strength would still be missed about half the time.\n",
        _table(["Mode", "Signal", "Trading days", "Tests", "Refused", "Samples", "Needed, raw", "Needed, corrected", "First signal date"], rows),
        "Anything weaker could be real and would not have shown up here. A dash means that no test had enough samples.\n",
    ])


def _range(low, high) -> str:
    return str(low) if low == high else f"{low} to {high}"


def _data(conn: psycopg.Connection) -> pd.DataFrame:
    """One row per source: its size, and how new it is."""
    counts = {source: rest for source, *rest in conn.execute("""
        SELECT s.source, count(*), min(o.observed_date)
        FROM observations o JOIN series s ON s.id = o.series_id GROUP BY s.source""")}
    rows = []
    for source, group in read.freshness(conn).groupby("source"):
        last = group.sort_values("observed_date").iloc[0]
        rows.append([source, *counts[source], group["observed_date"].max().date(), last["entity"], last["observed_date"].date()])
    return pd.DataFrame(rows, columns=["source", "count", "first", "newest", "last_entity", "last_day"])


def _data_section(conn: psycopg.Connection, data: pd.DataFrame) -> str:
    names = places.place_names()
    behind = [
        "none" if row.last_day == row.newest else f"{names.get(row.last_entity, row.last_entity)}, {row.last_day}"
        for row in data.itertuples()
    ]
    jobs = read.jobs(conn)
    failed = jobs[jobs["status"] == "failed"]
    state = "; ".join(f"{row.source} {'' if pd.isna(row.part) else row.part}".strip() for row in failed.itertuples())
    return "\n".join([
        "## Data used\n",
        _table(["Source", "Observations", "First day", "Newest day", "Furthest behind"], [
            [row.source, f"{row.count:,}", row.first, row.newest, late] for row, late in zip(data.itertuples(), behind)
        ]),
        f"In total {data['count'].sum():,} observations. An observation is one published version of one value, so a revised value counts"
        " more than once. \"Furthest behind\" is the company, article or place whose newest day is the oldest.\n",
        f"The latest load of these failed, so their data may be old: {state}.\n" if state else "No source or part has a failed latest load.\n",
    ])


def _traffic(conn: psycopg.Connection) -> dict[str, pd.DataFrame]:
    """Every place's traffic now, for each kind of ships that has data."""
    counts = {
        label: explore.ship_counts(conn, list(places.place_names()), ships)
        for ships, label in {"total": "All ships", "container": "Container ships"}.items()
    }
    traffic = {label: explore.traffic_now(table) for label, table in counts.items() if len(table)}
    return {label: now for label, now in traffic.items() if len(now)}


def _number(now: pd.DataFrame, state: str) -> int:
    return int((now["state"] == state).sum())


def _shipping_section(traffic: dict[str, pd.DataFrame]) -> str:
    lines = ["## Shipping now\n"]
    if not traffic:
        return "\n".join([*lines, "Not enough ship counts are stored to compare anything.\n"])
    lines.append(
        "Each place's newest 28-day average of ships per day, against the same weeks a year earlier. \"Slowed\" and \"up\" mean a"
        " change of at least 10% that is also outside the place's own usual range. This describes traffic. It does not predict a stock.\n")
    lines.append(_table(["Ships", "Places", *(state[2:] for state in STATES), "Middle place", "Newest day"], [
        [label, len(now), *(_number(now, state) for state in STATES), _percent(now["change_1_year"].median()), now["as_of"].max().date()]
        for label, now in traffic.items()
    ]))
    lines.append(
        "**Be careful with these.** The counts come from radio signals that ships send. Fewer signals received looks the same as fewer"
        " ships. When most places move the same way at once (the \"middle place\" column), tracking can be the cause as well as trade."
        " Compare a place with the others before reading much into it.\n")
    label, now = next(iter(traffic.items()))
    newest = now["as_of"].max()
    if signals.near_lunar_new_year([newest], 0)[0]:
        lines.append("The Lunar New Year falls in these weeks this year or last year. Its date moves, so changes now can mislead.\n")
    unusual = pd.concat([
        now[now["state"] == explore.SLOWED].sort_values("change_1_year"),
        now[now["state"] == explore.UP].sort_values("change_1_year", ascending=False),
    ])
    if unusual.empty:
        lines.append(f"{label}: no place is unusual now.\n")
    else:
        lines.append(f"### Unusual places, {label.lower()}\n")
        lines.append(_table(["Place", "State", "Ships per day", "Against a year ago", "Usual range", "Against 3 years ago"], [
            [row.place, row.state[2:], f"{row.ships_per_day:.1f}", _percent(row.change_1_year),
             f"{_percent(row.usual_low)} to {_percent(row.usual_high)}", _percent(row.change_3_years)]
            for row in unusual.itertuples()
        ]))
    return "\n".join(lines)


STATES = [explore.SLOWED, explore.UP, explore.NORMAL, explore.UNKNOWN]


def _limits_section(notes: list[str]) -> str:
    names = places.place_names()
    warnings = [
        [
            "all places" if warning.places == ["all"] else ", ".join(dict.fromkeys(names[place] for place in warning.places)),
            warning.start, warning.end or "goes on", f"{warning.note} ([{warning.document}]({warning.url}))",
        ] for warning in load_warnings()
    ]
    return "\n".join([
        "## Limits\n",
        *(f"- {note}" for note in notes),
        f"- PortWatch opened on {OPENED}, and split cargo ships into types such as container ships in {SPLIT.year}. So strict shipping"
        f" tests start on {OPENED} at the earliest, or on {SPLIT} for container ships and for places added in {SPLIT.year}. Places added later start later.",
        "- The cost of trading is not counted. A correlation, even a real one, does not show that ships or page views cause a return.",
        "- The tests are related to each other. They share the market, the dates and many ports, so they count for less than their number suggests.",
        "- An assumed delay stands in for the real publication date of ships, page views and online sales. It is chosen to be late rather than early.",
        "- The IMF announced that PortWatch updates pause from early 2027 while it changes its ship-data provider. From then on the"
        " newest day of the ship data stops moving. That is the source, not a fault here.",
        "",
        "### Known problems in the ship data\n",
        "Periods with an end are left out of the tests. The others stay in.\n",
        _table(["Where", "From", "To", "Problem"], warnings),
    ])


def _sources_section(data: pd.DataFrame) -> str:
    credits = [CREDIT.get(source, source) for source in data["source"]]
    return "\n".join(["## Sources\n", *(f"- {credit}" for credit in credits), ""])


def _table(header: list[str], rows: list[list]) -> str:
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join("| " + " | ".join(map(str, line)) + " |" for line in lines) + "\n"


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" + ("" if number == 1 else "s")


def _p(value: float) -> str:
    return "<0.0001" if value < 0.0001 else f"{value:.4f}"


def _percent(value: float) -> str:
    return "unknown" if pd.isna(value) else f"{value:+.0%}"
