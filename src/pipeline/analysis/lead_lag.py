"""The lead-lag tests: is a change in ships, page views or online sales followed by a return?

report(conn) returns everything as plain data. It needs no dashboard.

One test is one signal, one company, one horizon and one mode. All of them, in both modes, form
one grid, and the p-values are corrected for its whole size.
  strict        uses only what was public on the signal date. The only mode that can support a claim.
  exploratory   shipping only: pretends PortWatch had already been publishing since 2019, with
                today's delay. It shows more years, but nobody could have had that data then.

Each test runs on the earlier 75% of its samples. The latest 25% are held out: they are looked
at only to see whether a result that was found also holds in data that did not help to find it.
"""

import pandas as pd
import psycopg

from pipeline.analysis import places, read, signals, stats
from pipeline.analysis.returns import HORIZONS, forward_returns, non_overlapping
from pipeline.config import load_companies
from pipeline.connectors import portwatch, portwatch_ports, yahoo

MIN_SAMPLES = 20  # fewer than this in the test part, and no statistic is reported
MIN_HELD_OUT = 10  # fewer than this held out, and the check is not made
HELD_OUT = 0.25
ALPHA = 0.05
LAGS = {"portwatch": portwatch.LAG.days, "portwatch_ports": portwatch_ports.LAG.days}
SHIPS = {"container": "container ships", "total": "all ships"}

TOO_FEW = "too few samples"
NOTHING = "no lead found"
UNCHECKED = "found, hold-out too short to check"
FAILED = "found, but not in the hold-out"
CONFIRMED = "found, and again in the hold-out"

NOTES = [
    "Returns are the stock's minus SPY's, from the close of the trading day after the signal date.",
    "The samples of one test never overlap in time, so no correction for overlap is needed.",
    f"Correlations are rank correlations on the earlier {1 - HELD_OUT:.0%} of the samples. The latest"
    f" {HELD_OUT:.0%} are held out as a check. With fewer than {MIN_SAMPLES} samples to test on, nothing is reported.",
    "Corrected p-values use Benjamini-Hochberg over every test of the grid, strict and exploratory together.",
    "Both modes see today's revised history: values loaded before our first download are the IMF's and"
    " Census's latest versions, not the ones published at the time.",
    "Exploratory results use shipping data on dates when it was not yet public. They are not evidence of a lead.",
    "The companies, and the documents that link them to ports, were chosen in 2026 and applied to all"
    " earlier years, so there is hindsight in the choice.",
    "Weeks around the Lunar New Year, blackout days and known data gaps are left out.",
]


def report(conn: psycopg.Connection) -> dict:
    """The results as plain Python data: summary, tests, notes and settings."""
    results, _ = lead_lag(conn)
    return {
        "summary": summary(results).to_dict("records"),
        "tests": results.astype(object).where(results.notna(), None).to_dict("records"),
        "notes": NOTES,
        "settings": {
            "horizons_trading_days": list(HORIZONS), "minimum_samples": MIN_SAMPLES,
            "minimum_held_out": MIN_HELD_OUT, "held_out_share": HELD_OUT, "significance_level": ALPHA,
        },
    }


def lead_lag(conn: psycopg.Connection) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The results, one row per test, and the samples behind them, one row per point."""
    tickers = [company.ticker for company in load_companies()]
    prices = read.daily(conn, "yahoo", "adj_close_usd", [*tickers, yahoo.BENCHMARK])
    if yahoo.BENCHMARK not in prices or prices.shape[1] < 2:
        return evaluate(pd.DataFrame(columns=SAMPLE_COLUMNS)), pd.DataFrame(columns=SAMPLE_COLUMNS)
    prices = prices.dropna(subset=yahoo.BENCHMARK)
    frames = [
        samples(table, prices).assign(mode=mode, signal=name)
        for mode, name, table in all_signals(conn, prices.index)
    ]
    points = pd.concat(frames, ignore_index=True)[SAMPLE_COLUMNS]
    return evaluate(points), points


SAMPLE_COLUMNS = ["mode", "signal", "ticker", "horizon", "date", "change", "excess_return", "held_out"]


def all_signals(conn: psycopg.Connection, dates: pd.DatetimeIndex) -> list[tuple[str, str, pd.DataFrame]]:
    """(mode, name, table), where a table has one row per trading day and one column per ticker."""
    found = []
    links = places.exposure().drop_duplicates(["ticker", "place"])
    names = places.place_names()
    for source, prefix, label in (
        ("portwatch_ports", "port_calls", "Linked ports"), ("portwatch", "transits", "Linked chokepoints"),
    ):
        wanted = links[links["id"].map(lambda place: places.source_of(place)[0]) == source]
        group = {place: name for place, name in names.items() if name in set(wanted["place"])}
        for ships, ship_label in SHIPS.items():
            versions = read.versions(conn, source, f"{prefix}_{ships}", list(group))
            versions = places.drop_bad_days(versions)
            for mode in ("strict", "exploratory"):
                seen = versions if mode == "strict" else signals.assume_lag(versions, LAGS[source])
                changes = signals.known_change(seen, group, dates)
                changes[signals.near_lunar_new_year(dates, LAGS[source])] = float("nan")
                table = pd.DataFrame({
                    ticker: signals.basket(changes[list(rows)]) for ticker, rows in wanted.groupby("ticker")["place"]
                })
                found.append((mode, f"{label}, {ship_label}", table))

    companies = load_companies()
    articles = {title: company.ticker for company in companies for title in company.wikipedia_articles}
    views = read.versions(conn, "wikipedia", "page_views", list(articles))
    found.append(("strict", "Wikipedia page views", signals.known_change(views, articles, dates)))

    sales = read.versions(conn, "census", "ecommerce_sales_quarter_sa_usd", ["US"])
    growth = signals.quarterly_growth(sales, dates)
    consumer = [company.ticker for company in companies if "consumer" in company.exposure]
    found.append(("strict", "US online retail sales", pd.DataFrame({ticker: growth for ticker in consumer})))
    return found


def samples(signal: pd.DataFrame, prices: pd.DataFrame) -> pd.DataFrame:
    """The points of each test: a signal and the return after it, without overlap in time.

    Both tables have one row per trading day and one column per ticker.
    """
    points = []
    for horizon in HORIZONS:
        returns = forward_returns(prices, horizon, yahoo.BENCHMARK)
        for ticker in signal.columns.intersection(returns.columns):
            dates = non_overlapping(signal[ticker].notna() & returns[ticker].notna(), horizon)
            tested = round(len(dates) * (1 - HELD_OUT))
            points.append(pd.DataFrame({
                "ticker": ticker, "horizon": horizon, "date": dates,
                "change": signal.loc[dates, ticker].to_numpy(),
                "excess_return": returns.loc[dates, ticker].to_numpy(),
                "held_out": [i >= tested for i in range(len(dates))],
            }))
    return pd.concat(points, ignore_index=True) if points else pd.DataFrame(columns=SAMPLE_COLUMNS[2:])


def evaluate(points: pd.DataFrame) -> pd.DataFrame:
    """One row per test, with p-values corrected for the size of the whole grid."""
    rows = []
    for (mode, signal, ticker, horizon), test in points.groupby(["mode", "signal", "ticker", "horizon"], sort=False):
        held = test["held_out"].astype(bool)
        early, late = test[~held], test[held]
        nothing = {"correlation": None, "low": None, "high": None, "p_value": None}
        main = stats.rank_correlation(early["change"], early["excess_return"]) if len(early) >= MIN_SAMPLES else nothing
        check = stats.rank_correlation(late["change"], late["excess_return"]) if len(late) >= MIN_HELD_OUT else nothing
        rows.append({
            "mode": mode, "signal": signal, "ticker": ticker, "horizon_days": int(horizon),
            "samples": len(early), **main, "p_corrected": None,
            "held_out_samples": len(late), "held_out_correlation": check["correlation"],
            "held_out_p_value": check["p_value"],
            "first_date": test["date"].min().date().isoformat(), "last_date": test["date"].max().date().isoformat(),
        })
    results = pd.DataFrame(rows, columns=RESULT_COLUMNS)
    numbers = ["correlation", "low", "high", "p_value", "held_out_correlation", "held_out_p_value"]
    results[numbers] = results[numbers].astype(float)
    results["p_corrected"] = stats.adjust(results["p_value"])
    results["verdict"] = [verdict(row) for row in results.itertuples()]
    return results


RESULT_COLUMNS = [
    "mode", "signal", "ticker", "horizon_days", "samples", "correlation", "low", "high", "p_value", "p_corrected",
    "held_out_samples", "held_out_correlation", "held_out_p_value", "first_date", "last_date",
]


def verdict(row) -> str:
    if pd.isna(row.p_value):
        return TOO_FEW
    if row.p_corrected >= ALPHA:
        return NOTHING
    if pd.isna(row.held_out_p_value):
        return UNCHECKED
    same_direction = row.correlation * row.held_out_correlation > 0
    return CONFIRMED if same_direction and row.held_out_p_value < ALPHA else FAILED


def summary(results: pd.DataFrame) -> pd.DataFrame:
    """How many tests were run and what came out, per mode."""
    rows = []
    for mode, tests in results.groupby("mode", sort=False):
        ran = tests[tests["p_value"].notna()]
        rows.append({
            "mode": mode, "planned": len(tests), "too_few_samples": len(tests) - len(ran), "tested": len(ran),
            "raw_p_below_5_percent": int((ran["p_value"] < ALPHA).sum()),
            "expected_by_luck": round(len(ran) * ALPHA, 1),
            "found_after_correction": int((ran["p_corrected"] < ALPHA).sum()),
            "confirmed_in_hold_out": int((ran["verdict"] == CONFIRMED).sum()),
            "first_date": tests["first_date"].min(), "last_date": tests["last_date"].max(),
        })
    return pd.DataFrame(rows)
