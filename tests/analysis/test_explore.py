import numpy as np
import pandas as pd
import pytest

from pipeline.analysis import explore


def test_pair_compares_with_the_first_series_the_lag_earlier():
    days = pd.date_range("2024-01-01", "2024-12-31")
    x = pd.Series(np.arange(len(days), dtype=float), days)
    pairs = explore.pair(x, x, lag_days=28)
    assert (pairs["y"] - pairs["x"]).eq(28).all()
    assert pairs["date"].dt.day_name().eq("Friday").all()


def test_pair_does_not_repeat_a_quarterly_figure():
    days = pd.date_range("2022-01-01", "2024-12-31")
    daily = pd.Series(np.arange(len(days), dtype=float), days)
    quarterly = pd.Series(np.arange(12.0), pd.date_range("2022-03-31", periods=12, freq="QE"))
    assert len(explore.pair(daily, quarterly, 0)) == 12
    ahead = explore.pair(quarterly, daily, 30)
    assert len(ahead) == 11 and ahead["date"][0] == pd.Timestamp("2022-04-30")  # the last quarter's day is still to come
    assert explore.pair(daily, daily.head(0), 0).empty


def test_pair_does_not_carry_old_values_forward():
    old = pd.Series(1.0, pd.date_range("2020-01-01", "2020-03-01"))
    new = pd.Series(1.0, pd.date_range("2020-01-01", "2021-01-01"))
    assert explore.pair(old, new, 0)["date"].max() <= pd.Timestamp("2020-03-08")


def test_year_on_year_allows_for_quarters_that_end_on_a_weekday():
    values = pd.Series([100.0, 50, 120, -5, 30], pd.to_datetime(["2023-02-12", "2023-05-07", "2024-02-18", "2024-05-12", "2025-05-11"]))
    growth = explore.year_on_year(values)
    assert growth.round(4).to_dict() == {pd.Timestamp("2024-02-18"): 0.2, pd.Timestamp("2024-05-12"): -1.1}


def test_traffic_is_compared_with_the_places_own_past():
    days = pd.date_range("2019-01-01", "2025-06-30")
    rng = np.random.default_rng(2)
    table = pd.DataFrame({name: rng.poisson(40, len(days)).astype(float) for name in ("steady", "fell", "grew")}, days)
    table["new"] = table["steady"].where(days > "2025-01-01")
    table.loc["2025-01-01":, "fell"] *= 0.7  # six months ago, and still slow
    table.loc["2025-06-01":, "grew"] *= 1.5
    now = explore.traffic_now(table).set_index("place")
    assert now["state"].to_dict() == {
        "steady": explore.NORMAL, "fell": explore.SLOWED, "grew": explore.UP, "new": explore.UNKNOWN}
    assert now["change_1_year"]["fell"] == pytest.approx(-0.3, abs=0.06)


def test_each_place_is_judged_on_its_own_newest_day():
    """Ports are published some days behind the chokepoints. Their average must not slide on without data."""
    days = pd.date_range("2020-01-01", "2026-12-20")
    daily = pd.DataFrame({"route": 50.0, "port": 50.0}, index=days)
    daily.loc["2026-12-19":, "port"] = float("nan")
    now = explore.traffic_now(daily).set_index("place")
    assert now["as_of"].to_dict() == {"route": pd.Timestamp("2026-12-20"), "port": pd.Timestamp("2026-12-18")}
