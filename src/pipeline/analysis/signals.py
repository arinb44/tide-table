"""Signals: what someone could have known on a given day, turned into one number.

The number is a change against the same weeks a year earlier: the average of the newest 28
days, divided by the average of the same 28 days 364 days before. 364 is 52 whole weeks, so
the same weekdays are compared, and the yearly season drops out.
"""

import numpy as np
import pandas as pd

WINDOW = 28
YEAR = 364
FEWEST_DAYS = 24  # of the 28; blackout days are missing on purpose
FEWEST_A_DAY = 0.5  # below this a year ago, one ship more or less looks like a boom
OLDEST = 21  # days; an older newest value means the source stopped, so there is no signal

# First day of the Lunar New Year. Factories close, so ship traffic falls and then catches up,
# up to three weeks earlier or later than the year before.
LUNAR_NEW_YEAR = pd.to_datetime([
    "2019-02-05", "2020-01-25", "2021-02-12", "2022-02-01", "2023-01-22",
    "2024-02-10", "2025-01-29", "2026-02-17", "2027-02-06", "2028-01-26",
])


def assume_lag(versions: pd.DataFrame, days: int) -> pd.DataFrame:
    """Exploratory mode: pretend the first version of each value was public `days` later.

    Nobody could have had that data then, so results from this are never evidence of a lead.
    """
    first = versions.sort_values("available_date").drop_duplicates(["entity", "observed_date"])
    return first.assign(available_date=first["observed_date"] + pd.Timedelta(days=days))


def known_change(versions: pd.DataFrame, group: dict[str, str], dates: pd.DatetimeIndex) -> pd.DataFrame:
    """The change against a year earlier, as it was known at the end of each date.

    `versions` has the columns entity, observed_date, available_date and value. Entities with
    the same `group` are added up, and a day counts only when all of them have a value.
    Returns one row per date and one column per group; 0.1 means 10% more than a year before.

    It walks forward through time. At each date it first files the versions published since the
    date before, a later version replacing an earlier one, and only then calculates. So a
    value or a correction cannot reach any date before its own available_date.
    """
    dates = pd.DatetimeIndex(dates).sort_values()
    entities = sorted(group, key=lambda entity: (group[entity], entity))
    groups = sorted(set(group.values()))
    versions = versions[versions["entity"].isin(entities)].sort_values("available_date", kind="stable")
    if versions.empty or dates.empty:
        return pd.DataFrame(np.nan, index=dates, columns=groups)

    first_of_group = np.searchsorted([group[entity] for entity in entities], groups)
    row = versions["entity"].map({entity: i for i, entity in enumerate(entities)}).to_numpy()
    padding = YEAR + WINDOW  # so that a year before the first day is an empty cell, not an error
    start = versions["observed_date"].min()
    column = (versions["observed_date"] - start).dt.days.to_numpy() + padding
    value = versions["value"].to_numpy()

    known = np.full((len(entities), column.max() + 1), np.nan)
    newest = np.zeros(len(entities), dtype=int)  # column of each entity's newest known day
    published = np.searchsorted(versions["available_date"].to_numpy(), dates.to_numpy(), side="right")
    todays_column = (dates - start).days.to_numpy() + padding
    window = np.arange(-WINDOW + 1, 1)
    out = np.full((len(dates), len(groups)), np.nan)
    done = 0
    for i, upto in enumerate(published):
        new = slice(done, upto)
        known[row[new], column[new]] = value[new]
        np.maximum.at(newest, row[new], column[new])
        done = upto
        end = np.minimum.reduceat(newest, first_of_group)  # the last day all of a group is known
        columns = np.repeat(end, np.diff([*first_of_group, len(entities)]))[:, None] + window
        columns = np.maximum(columns, padding - 1)  # nothing known yet: an empty cell
        each = np.arange(len(entities))[:, None]
        now = _average(np.add.reduceat(known[each, columns], first_of_group))
        before = _average(np.add.reduceat(known[each, columns - YEAR], first_of_group))
        usable = (todays_column[i] - end <= OLDEST) & (before >= FEWEST_A_DAY)
        out[i, usable] = now[usable] / before[usable] - 1
    return pd.DataFrame(out, index=dates, columns=groups)


def _average(days: np.ndarray) -> np.ndarray:
    """The mean of each row, or missing if too few of its days have a value."""
    have = ~np.isnan(days)
    count = have.sum(axis=1)
    total = np.where(have, days, 0).sum(axis=1)
    return np.where(count >= FEWEST_DAYS, total / np.maximum(count, 1), np.nan)


def smooth(daily: pd.DataFrame) -> pd.DataFrame:
    """The 28-day average of a table with one row per day. For charts, on the newest versions."""
    days = daily.asfreq("D")
    return days.rolling(WINDOW, min_periods=FEWEST_DAYS).mean().where(days.bfill().notna())  # stop at each column's own newest day


def change(daily: pd.DataFrame, years: int = 1) -> pd.DataFrame:
    """The change of the 28-day average against the same weeks `years` earlier. For charts."""
    average = smooth(daily)
    before = average.shift(YEAR * years)
    return average / before.where(before >= FEWEST_A_DAY) - 1


def add_up(daily: pd.DataFrame, group: dict[str, str]) -> pd.DataFrame:
    """Add the columns of one group, such as Shanghai's two ports. Missing if one is missing."""
    names = daily.columns.map(group)
    return pd.DataFrame({name: daily.loc[:, names == name].sum(axis=1, skipna=False) for name in dict.fromkeys(names)})


def near_lunar_new_year(dates: pd.DatetimeIndex, lag: int) -> np.ndarray:
    """True where the 28 days, or the same days a year before, touch the holiday's weeks.

    `lag` is how many days old the newest value is on a date. The holiday's weeks run from 7
    days before the new year to 21 days after.
    """
    end = pd.DatetimeIndex(dates) - pd.Timedelta(days=lag)
    touched = np.zeros(len(end), dtype=bool)
    for shift in (0, YEAR):
        for new_year in LUNAR_NEW_YEAR:
            days = (end - pd.Timedelta(days=shift) - new_year).days
            touched |= (days >= -7) & (days <= 21 + WINDOW - 1)
    return touched


def basket(changes: pd.DataFrame) -> pd.Series:
    """A company's places as one number: their plain average, if at least half are known.

    Equal weights, because no document says how much of a company's trade uses which port.
    """
    return changes.mean(axis=1).where(changes.notna().mean(axis=1) >= 0.5)


def quarterly_growth(versions: pd.DataFrame, dates: pd.DatetimeIndex) -> pd.Series:
    """Growth of the newest known quarter against a year earlier, on the date it became known.

    One value per release, on the first of `dates` from its publication on; other dates are missing.
    """
    out = pd.Series(np.nan, index=dates)
    for published in sorted(versions["available_date"].unique()):
        at = dates.searchsorted(published)
        if at == len(dates) or published < dates[0]:
            continue
        known = versions[versions["available_date"] <= dates[at]].sort_values("available_date")
        quarters = known.groupby("observed_date")["value"].last()
        quarter = quarters.index[-1]
        before = quarters.get(quarter - pd.DateOffset(years=1) + pd.offsets.MonthEnd(0))
        # A later correction of old quarters is not news about a new one.
        if before and known.loc[known["observed_date"] == quarter, "available_date"].min() == published:
            out.iloc[at] = quarters.iloc[-1] / before - 1
    return out
