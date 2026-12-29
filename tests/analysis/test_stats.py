"""The statistics on made-up data where the right answer is known."""

import numpy as np
import pandas as pd
import pytest

from pipeline.analysis import lead_lag, stats

DAYS = pd.bdate_range("2019-01-01", periods=1700)


def made_up(rng, tickers: int, lead: float = 0.0) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Slow-moving signals and noisy prices. With `lead`, ticker T0 follows its signal by a day or more."""
    names = [f"T{i}" for i in range(tickers)]
    noise = rng.normal(size=(len(DAYS), tickers))
    signal = pd.DataFrame(noise, DAYS, names).ewm(span=28).mean()
    signal /= signal.std()
    market = rng.standard_t(4, size=len(DAYS)) * 0.007
    daily = pd.DataFrame(rng.standard_t(4, size=noise.shape) * 0.012, DAYS, names)
    daily["T0"] += lead * signal["T0"].shift(2).fillna(0)  # known on t, first earned from t+1 to t+2
    returns = daily.add(market, axis=0).assign(SPY=market)
    return signal, (1 + returns).cumprod()


def run(signal, prices) -> pd.DataFrame:
    return lead_lag.evaluate(lead_lag.samples(signal, prices).assign(mode="strict", signal="made up"))


def test_a_planted_lead_is_found_and_survives_the_hold_out():
    results = run(*made_up(np.random.default_rng(1), tickers=12, lead=0.006))
    found = results[results["p_corrected"] < 0.05]
    assert set(found["ticker"]) == {"T0"}
    weekly = found.set_index("horizon_days").loc[5]
    assert weekly["correlation"] > 0.3 and weekly["verdict"] == lead_lag.CONFIRMED
    assert weekly["samples"] >= 200 and weekly["held_out_samples"] >= 70


def test_noise_gives_the_expected_false_positives():
    rng = np.random.default_rng(7)
    grids = [run(*made_up(rng, tickers=8)) for _ in range(120)]
    raw = pd.concat(grids)["p_value"].dropna()
    assert len(raw) > 2500
    assert 0.035 < (raw < 0.05).mean() < 0.065
    # With nothing to find, a corrected grid should report anything at all about 5% of the time.
    assert sum((grid["p_corrected"] < 0.05).any() for grid in grids) / len(grids) < 0.12


def test_benjamini_hochberg_on_a_worked_example():
    p = pd.Series([0.01, None, 0.04, 0.03, 0.005])
    assert stats.adjust(p).round(4).tolist()[0] == 0.02
    assert stats.adjust(p).dropna().round(4).tolist() == [0.02, 0.04, 0.04, 0.02]
    assert pd.isna(stats.adjust(p)[1])


def test_rank_correlation():
    x = pd.Series(range(30), dtype=float)
    assert stats.rank_correlation(x, x**3)["correlation"] == pytest.approx(1, abs=1e-5)
    assert stats.rank_correlation(x, -x)["p_value"] < 1e-6
    assert stats.rank_correlation(x, x * 0)["p_value"] is None  # a flat series has no correlation
    assert stats.rank_correlation(x.head(3), x.head(3))["p_value"] is None
    # r = 0.5 with 28 pairs: z = 0.5493 / sqrt(1.06 / 25) = 2.668, so p = 0.0076
    half = stats.rank_correlation(*_with_correlation(0.5, 28))
    assert half["p_value"] == pytest.approx(0.0076, abs=0.0015)
    assert half["low"] < 0.5 < half["high"]


def _with_correlation(target: float, n: int) -> tuple[pd.Series, pd.Series]:
    rng = np.random.default_rng(0)
    while True:
        x, y = pd.Series(rng.permutation(n)), pd.Series(rng.permutation(n))
        y = (x + y * 1.5).rank()
        if abs(x.corr(y) - target) < 0.005:
            return x, y


def test_too_few_samples_give_no_statistic():
    signal, prices = made_up(np.random.default_rng(3), tickers=2)
    results = run(signal.iloc[:100], prices.iloc[:100])
    few = results[results["samples"] < lead_lag.MIN_SAMPLES]
    assert len(few) == len(results)
    assert few[["correlation", "p_value", "p_corrected"]].isna().all(axis=None)
    assert set(few["verdict"]) == {lead_lag.TOO_FEW}
