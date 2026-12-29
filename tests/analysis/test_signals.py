"""No signal may see the future. Each test plants something that became known later."""

import numpy as np
import pandas as pd
import pytest

from pipeline.analysis import signals
from pipeline.analysis.returns import forward_returns, non_overlapping


def ship_days(entity="A", start="2022-01-01", days=900, lag=9, seed=1) -> pd.DataFrame:
    observed = pd.date_range(start, periods=days)
    return pd.DataFrame({
        "entity": entity, "observed_date": observed, "available_date": observed + pd.Timedelta(days=lag),
        "value": np.random.default_rng(seed).poisson(30, days).astype(float),
    })


DATES = pd.bdate_range("2023-03-01", "2024-05-31")


def test_a_later_revision_changes_nothing_before_it_was_published():
    original = ship_days()
    published = pd.Timestamp("2024-01-15")
    history = original[original["observed_date"] < "2023-12-20"]
    revision = history.assign(value=history["value"] * np.linspace(1, 9, len(history)), available_date=published)
    before = signals.known_change(original, {"A": "A"}, DATES)["A"]
    after = signals.known_change(pd.concat([original, revision]), {"A": "A"}, DATES)["A"]
    assert before.notna().all()
    pd.testing.assert_series_equal(after[after.index < published], before[before.index < published])
    assert (after[after.index >= published] != before[before.index >= published]).any()


def test_a_value_counts_only_from_its_available_date():
    original = ship_days()
    late = original["observed_date"].between("2023-10-01", "2023-10-28")
    planted = original.assign(value=original["value"].where(~late, 5000.0))
    planted.loc[late, "available_date"] = pd.Timestamp("2023-12-01")
    signal = signals.known_change(planted, {"A": "A"}, DATES)["A"]
    without = signals.known_change(original[~late], {"A": "A"}, DATES)["A"]
    early = signal.index < "2023-12-01"
    pd.testing.assert_series_equal(signal[early], without[early])
    # A year later the planted weeks are the base of the comparison, so by then they do matter.
    assert not signal[~early].equals(without[~early])


def test_the_walk_through_time_equals_a_fresh_calculation_on_each_date():
    a, b = ship_days(seed=2), ship_days("B", seed=3)
    revised = a.sample(200, random_state=1)
    revised = revised.assign(value=revised["value"] + 7, available_date=revised["available_date"] + pd.Timedelta(days=40))
    versions = pd.concat([a, b, revised])
    fast = signals.known_change(versions, {"A": "both", "B": "both"}, DATES)["both"]
    for date in DATES[::25]:
        known = versions[versions["available_date"] <= date].sort_values("available_date")
        known = known.drop_duplicates(["entity", "observed_date"], keep="last")
        daily = known.pivot(index="observed_date", columns="entity", values="value")
        slow = signals.change(signals.add_up(daily, {"A": "both", "B": "both"}))["both"].dropna().iloc[-1]
        assert fast[date] == pytest.approx(slow)


def test_a_group_needs_all_its_members():
    half = ship_days("B")
    half["available_date"] = half["available_date"].clip(lower=pd.Timestamp("2024-01-10"))
    signal = signals.known_change(pd.concat([ship_days(), half]), {"A": "both", "B": "both"}, DATES)["both"]
    assert signal[signal.index < "2024-01-10"].isna().all()
    assert signal[signal.index >= "2024-01-10"].notna().all()


def test_no_signal_when_the_source_stopped_or_ships_are_few():
    stopped = ship_days(days=600)  # to August 2023
    signal = signals.known_change(stopped, {"A": "A"}, DATES)["A"]
    last = stopped["observed_date"].max()
    assert signal[signal.index <= last + pd.Timedelta(days=signals.OLDEST)].notna().all()
    assert signal[signal.index > last + pd.Timedelta(days=signals.OLDEST)].isna().all()
    rare = ship_days().assign(value=0.2)
    assert signals.known_change(rare, {"A": "A"}, DATES).isna().all(axis=None)
    assert signals.known_change(rare.head(0), {"A": "A"}, DATES).isna().all(axis=None)


def test_exploratory_mode_uses_the_first_version_with_the_assumed_lag():
    first = ship_days(days=5).assign(available_date=pd.Timestamp("2024-12-31"))
    second = first.assign(value=0.0, available_date=pd.Timestamp("2025-06-01"))
    assumed = signals.assume_lag(pd.concat([second, first]), 11).sort_values("observed_date")
    assert (assumed["available_date"] - assumed["observed_date"]).eq(pd.Timedelta(days=11)).all()
    assert assumed["value"].tolist() == first["value"].tolist()


def test_quarterly_growth_appears_once_on_the_release_and_ignores_later_corrections():
    ends = pd.date_range("2022-03-31", periods=8, freq="QE")
    quarters = pd.DataFrame({
        "entity": "US", "observed_date": ends, "available_date": ends + pd.Timedelta(days=55),
        "value": [100, 110, 120, 130, 110, 121, 132, 143.0],
    })
    dates = pd.bdate_range("2022-01-03", "2024-06-28")
    growth = signals.quarterly_growth(quarters, dates).dropna()
    assert growth.round(4).tolist() == [0.1, 0.1, 0.1, 0.1]
    assert all(date >= release for date, release in zip(growth.index, quarters["available_date"][4:]))
    correction = quarters.iloc[[4]].assign(value=999.0, available_date=pd.Timestamp("2024-04-10"))
    pd.testing.assert_series_equal(signals.quarterly_growth(pd.concat([quarters, correction]), dates).dropna(), growth)


def test_lunar_new_year_weeks_of_either_year_are_marked():
    # The new year was on 29 January 2025 and on 10 February 2024.
    dates = pd.to_datetime(["2025-01-20", "2025-01-23", "2025-02-10", "2025-06-10"])
    assert signals.near_lunar_new_year(dates, lag=0).tolist() == [False, True, True, False]
    assert signals.near_lunar_new_year(dates, lag=9).tolist() == [False, False, True, False]


def test_a_basket_needs_half_of_its_places():
    changes = pd.DataFrame({"a": [0.1, 0.1], "b": [0.3, None], "c": [0.2, None]})
    basket = signals.basket(changes)
    assert basket[0] == pytest.approx(0.2) and pd.isna(basket[1])


def test_returns_start_at_the_close_after_the_signal_date():
    days = pd.bdate_range("2024-01-01", periods=12)
    prices = pd.DataFrame({"X": 100.0, "SPY": 100.0}, index=days)
    # A jump on the signal date and on the day after is over before anyone can act on the signal.
    prices.loc[days[3]:, "X"] = 150.0
    prices.loc[days[4]:, "X"] = 200.0
    prices.loc[days[6]:, "X"] = 220.0
    prices.loc[days[9]:, "X"] = 999.0
    prices.loc[days[8]:, "SPY"] = 105.0
    returns = forward_returns(prices, horizon=4)["X"]
    assert returns[days[3]] == pytest.approx(220 / 200 - 1 - 0.05)  # from the close of day 4 to that of day 8
    assert returns.tail(5).isna().all()  # not over yet
    assert "SPY" not in forward_returns(prices, 4)


def test_samples_do_not_overlap():
    days = pd.bdate_range("2024-01-01", periods=30)
    usable = pd.Series([i not in (0, 5, 6) for i in range(30)], index=days)
    picked = [days.get_loc(date) for date in non_overlapping(usable, 5)]
    assert picked == [1, 7, 12, 17, 22, 27]
