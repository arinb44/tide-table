"""The price matrix may not see the future, may not find skill in noise, and must find a real pattern."""

from datetime import timedelta

import numpy as np
import pandas as pd
import pytest

from made_up import END, START, fill
from pipeline import store
from pipeline.analysis import forecast
from pipeline.analysis.returns import HORIZONS
from pipeline.config import load_commodities, load_companies
from pipeline.connectors import Observation

INDUSTRY = {"A": "One", "B": "One", "C": "Two", "D": "Two"}
CUT = pd.Timestamp("2025-06-02")
SOURCES = ["yahoo", "portwatch_ports", "portwatch", "wikipedia", "census", "sec_edgar", "yahoo_futures", "imf_prices", "world_bank_prices"]


def made_up_market(seed: int, strength: float = 0.0, days: int = 1300) -> tuple[pd.DataFrame, dict]:
    """Random prices and two slow inputs. With a strength, the first input moves the next days' returns."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2020-01-01", periods=days, name="observed_date")
    inputs = {}
    for name in ("signal", "noise"):
        steps = rng.normal(0, 1, (days, 4))
        for i in range(1, days):
            steps[i] = 0.9 * steps[i - 1] + 0.19**0.5 * steps[i]
        inputs[name] = pd.DataFrame(steps, index=dates, columns=list(INDUSTRY))
    returns = 0.015 * (rng.normal(0, 1, (days, 4)) + strength * inputs["signal"].shift(2).fillna(0).to_numpy())
    return pd.DataFrame(100 * np.cumprod(1 + returns, axis=0), index=dates, columns=list(INDUSTRY)), inputs


def scored(prices: pd.DataFrame, inputs: dict) -> pd.DataFrame:
    return forecast.score(forecast.backtest(forecast.with_baskets(prices, INDUSTRY), inputs, INDUSTRY))


def test_noise_is_not_called_skill():
    scores = pd.concat([scored(*made_up_market(seed, days=1500)) for seed in range(20)])
    judged = scores["p_corrected"].notna()
    assert len(scores) == 20 * 6 * 3 and set(scores.loc[judged, "horizon"]) == set(HORIZONS)
    assert scores.loc[~judged, "skill"].eq(0).all()  # the model said "no change" every day, so there is nothing to judge
    assert scores["uses_model"].mean() <= 0.05
    assert scores.groupby("horizon")["coverage"].mean().between(0.75, 0.85).all()


def test_a_planted_pattern_is_found():
    scores = scored(*made_up_market(1, strength=0.4)).set_index(["name", "horizon"])
    week = scores.xs(5, level="horizon")
    assert week["uses_model"].all() and (week["skill"] > 0.1).all()


def test_the_interval_is_that_of_a_t_test():
    values, tail = forecast._student(8)
    assert np.interp([1.860, 2.306, 3.355], values, tail) == pytest.approx([0.05, 0.025, 0.005], abs=1e-4)  # from a printed table
    gain = np.repeat([1.0, 2, 3, 4, 5, 6, 7, 8, 9], 120)  # nine blocks of 120 days: mean 5, standard error 0.9129
    low, high, p_value = forecast._interval(gain, np.full(1080, 10.0), 120)
    assert (low, high) == pytest.approx((0.5 - 2.306 * 0.09129, 0.5 + 2.306 * 0.09129), abs=1e-4)
    assert 0 < p_value < 0.005
    assert np.isnan(forecast._interval(gain[:600], np.full(600, 10.0), 120)).all()  # five blocks are too few


def test_nothing_after_a_day_changes_what_was_said_on_it():
    prices, inputs = made_up_market(2, strength=0.4)
    day = prices.index[1100]
    before = forecast.backtest(forecast.with_baskets(prices[:day], INDUSTRY), {k: v[:day] for k, v in inputs.items()}, INDUSTRY)
    later = prices.index > day
    prices[later] *= 7
    for table in inputs.values():
        table[later] = -50.0
    after = forecast.backtest(forecast.with_baskets(prices, INDUSTRY), inputs, INDUSTRY)
    said = ["name", "horizon", "date", "predicted", "low", "high", "low_unchanged", "high_unchanged"]
    assert before["date"].max() == day
    pd.testing.assert_frame_equal(after.loc[after["date"] <= day, said].reset_index(drop=True), before[said])
    # What had an outcome by then has the same one; the others were still open.
    over = before["actual"].notna().to_numpy()
    pd.testing.assert_series_equal(after.loc[after["date"] <= day, "actual"].reset_index(drop=True)[over], before["actual"][over])


def test_a_fit_ends_before_the_forecast_begins():
    """A return that is still open on the day of a fit must not move it, not even by its last day."""
    prices, inputs = made_up_market(3)
    levels = forecast.with_baskets(prices, INDUSTRY)
    seen = []
    original = forecast.fit
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(forecast, "fit", lambda x, y, horizon: seen.append((len(x), horizon)) or original(x, y, horizon))
        said = forecast.backtest(levels, inputs, INDUSTRY)
    for horizon in HORIZONS:
        first = levels.index.get_loc(said.loc[said["horizon"] == horizon, "date"].min())
        length = next(size for size, of in seen if of == horizon)
        last_sample = forecast.VOLATILITY + length - 1
        assert last_sample + 1 + horizon < first


def test_a_late_listing_moves_no_index():
    dates = pd.bdate_range("2020-12-28", periods=6)
    prices = pd.DataFrame({"MATX": [50, 55, 55, 55, 55, 55.0], "ZIM": [np.nan, np.nan, np.nan, 11, 12.1, 12.1]}, index=dates)
    index = forecast.with_baskets(prices, {"MATX": "Ocean", "ZIM": "Ocean"})["Ocean"]
    assert index.tolist() == pytest.approx([100, 110, 110, 110, 115.5, 115.5])


def test_yearly_change_uses_what_was_known():
    ends = pd.to_datetime(["2023-10-28", "2024-02-03", "2024-11-02", "2024-11-02"])
    quarters = pd.DataFrame({
        "observed_date": ends, "available_date": pd.to_datetime(["2023-11-20", "2024-03-10", "2024-11-25", "2025-01-10"]),
        "value": [100.0, 500, 110, 120],
    })
    dates = pd.to_datetime(["2024-11-22", "2024-11-25", "2025-01-09", "2025-01-10", "2025-12-01"])
    change = forecast.yearly_change(quarters, dates, 250)
    assert change.round(6).tolist()[1:4] == [0.1, 0.1, 0.2]
    assert change.isna().tolist() == [True, False, False, False, True]  # no year before, and then too old


def test_the_locked_period_is_scored_only_when_asked():
    prices, inputs = made_up_market(4)
    prices.index = pd.bdate_range(end="2026-12-01", periods=len(prices))
    inputs = {name: table.set_axis(prices.index) for name, table in inputs.items()}
    said = forecast.backtest(forecast.with_baskets(prices, INDUSTRY), inputs, INDUSTRY)
    known, locked = forecast.score(said), forecast.score(said, locked=True)
    assert locked["skill"].notna().all()  # also at 60 days, where there is too little for an interval
    assert known["last_date"].max() < forecast.LOCKED_FROM <= locked["first_date"].min()
    spoiled = said.assign(actual=said["actual"].where(said["outcome_date"] < forecast.LOCKED_FROM, 9.0))
    pd.testing.assert_frame_equal(forecast.score(spoiled), known)

    # A model that is good only from then on is still not in use there, so its own range is not what counts.
    late, rng = said["date"] >= forecast.LOCKED_FROM, np.random.default_rng(0)
    better = said.assign(predicted=said["predicted"].where(~late, said["actual"] + rng.normal(0, 0.001, len(said))))
    better.loc[late, ["low", "high"]] = 9.0
    judged = forecast.score(better, locked=True)
    assert (judged["skill"] > 0.9).all() and not judged["uses_model"].any() and not known["uses_model"].any()
    assert judged["coverage"].tolist() == locked["coverage"].tolist()


@pytest.fixture
def filled(conn):
    """made_up.py, with what else the inputs need."""
    fill(conn)
    rng = np.random.default_rng(8)
    days = [START + timedelta(days=i) for i in range((END - START).days)]
    trading = [day for day in days if day.weekday() < 5]
    store.save(conn, "yahoo", [
        Observation(metric, ticker, day, day, float(size * rng.uniform(1, 1.3)))
        for metric, size in (("close_usd", 50), ("volume_shares", 1e6)) for ticker in ("TGT", "ZIM") for day in trading
    ])
    ends = [day for day in days if (day + timedelta(days=1)).day == 1]
    for price in {price for commodity in load_commodities() for price in commodity.prices}:
        every, lag = (trading, 1) if price.source == "yahoo_futures" else (ends, 30)
        store.save(conn, price.source, [
            Observation(price.metric, price.entity, day, day + timedelta(days=lag), float(80 * rng.uniform(1, 1.3))) for day in every
        ])
    return conn


def test_no_source_can_reach_back(filled):
    """Everything that became known after a day is changed, for each source, and corrections are added."""
    tickers = [company.ticker for company in load_companies()]
    industry = {company.ticker: company.industry for company in load_companies()}

    def run():
        prices, close, inputs = forecast.read_data(filled, tickers)
        said = forecast.backtest(forecast.with_baskets(prices, industry), inputs, industry)
        until = said[said["date"] <= CUT].drop(columns=["outcome_date", "actual"]).reset_index(drop=True)
        return until, {"prices": prices[:CUT], "close": close[:CUT], **{name: table[:CUT] for name, table in inputs.items()}}

    said, inputs = run()
    assert len(said) and all(table.notna().any(axis=None) for table in inputs.values())
    scale = "UPDATE observations SET value = value * (1.5 + random()) FROM series WHERE id = series_id AND source = %s AND available_date "
    for source in SOURCES:
        assert filled.execute(scale + "> %s", [source, CUT]).rowcount, source
        # A correction of an old day, and an old day that nobody had seen before.
        filled.execute(
            "INSERT INTO observations (series_id, observed_date, available_date, value) SELECT series_id, observed_date + shift, %s, value * 3"
            " FROM observations JOIN series ON id = series_id CROSS JOIN (VALUES (0), (1)) moved (shift)"
            " WHERE source = %s AND observed_date + shift < %s ON CONFLICT DO NOTHING", [CUT + pd.Timedelta(days=1), source, CUT])
    after, same = run()
    pd.testing.assert_frame_equal(after, said)
    for name in inputs:
        pd.testing.assert_frame_equal(same[name], inputs[name])

    # The test means something only if each source does reach the inputs.
    for source in SOURCES:
        filled.execute(scale + "<= %s", [source, CUT])
        before, same = same, run()[1]
        assert any(not same[name].equals(before[name]) for name in same), source


def test_every_cell_has_a_price_or_a_reason(filled):
    result = forecast.price_matrix(filled)
    table = result["forecasts"]
    assert len(table) == len(result["scores"]) == 17 * 3
    assert list(table) == forecast.FORECASTS and list(result["scores"]) == forecast.SCORES
    there = table[table["name"].isin(["TGT", "ZIM", "Retail", "Ocean shipping"])]
    assert there["reason"].isna().all() and (there["low"] < there["centre"]).all() and (there["centre"] < there["high"]).all()
    assert (there.loc[~there["uses_model"], "centre"] == there.loc[~there["uses_model"], "last"]).all()
    absent = table.drop(there.index)
    assert absent["reason"].notna().all() and absent[["centre", "low", "high"]].isna().all(axis=None)
    close = filled.execute("SELECT value FROM observation_versions WHERE metric = 'close_usd' AND entity = 'TGT' ORDER BY observed_date DESC LIMIT 1").fetchone()[0]
    assert table.loc[table["name"] == "TGT", "last"].eq(close).all()


def test_a_late_price_keeps_its_own_date(filled):
    newest = filled.execute("SELECT max(observed_date) FROM observation_versions WHERE entity = 'TGT' AND metric = 'close_usd'").fetchone()[0]
    filled.execute("DELETE FROM observations USING series WHERE id = series_id AND source = 'yahoo' AND entity = 'TGT' AND observed_date = %s", [newest])
    table = forecast.price_matrix(filled)["forecasts"].drop_duplicates("name").set_index("name")
    assert table["as_of"].eq(pd.Timestamp(newest)).all()
    late = table["last_date"] < table["as_of"]
    assert late[["TGT", "Retail"]].all() and not late[["ZIM", "Ocean shipping"]].any()


@pytest.mark.parametrize("what", ["nothing", "one day", "one source", "no prices", "no traded price"])
def test_missing_data_gives_reasons(filled, what):
    filled.execute({
        "nothing": "TRUNCATE observations",
        "one day": "DELETE FROM observations o WHERE observed_date > (SELECT min(observed_date) FROM observations WHERE series_id = o.series_id)",
        "one source": "DELETE FROM observations USING series WHERE id = series_id AND source <> 'yahoo'",
        "no prices": "DELETE FROM observations USING series WHERE id = series_id AND source = 'yahoo'",
        "no traded price": "DELETE FROM observations USING series WHERE id = series_id AND metric = 'close_usd'",
    }[what])
    table = forecast.price_matrix(filled)["forecasts"]
    assert len(table) == 17 * 3
    assert (table["centre"].notna() == table["reason"].isna()).all()
    assert table["centre"].notna().any() == (what in ("one source", "no traded price"))
