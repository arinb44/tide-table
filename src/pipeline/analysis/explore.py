"""For looking rather than testing: today's traffic, and any two series side by side.

Everything here uses the newest version of every value.
"""

import pandas as pd
import psycopg

from pipeline.analysis import places, read, signals

SLOWED, NORMAL, UP, UNKNOWN = "▼ Slowed", "● Normal", "▲ Up", "○ Cannot compare"


def ship_counts(conn: psycopg.Connection, ids: list[str], ships: str) -> pd.DataFrame:
    """Ships per day, one column per place name, with split harbours added up and bad days left out.

    `ships` is a type from PortWatch: total, container, tanker and so on.
    """
    names = places.place_names()
    wanted = {names[place] for place in ids}
    group = {place: name for place, name in names.items() if name in wanted}  # both halves of a harbour
    tables = []
    for source, prefix in dict.fromkeys(places.source_of(place) for place in group):
        found = read.latest(conn, source, f"{prefix}_{ships}", list(group))
        if not found.empty:
            wide = places.drop_bad_days(found).pivot(index="observed_date", columns="entity", values="value")
            tables.append(signals.add_up(wide, group))
    return pd.concat(tables, axis=1).sort_index() if tables else pd.DataFrame()


def traffic_now(daily: pd.DataFrame) -> pd.DataFrame:
    """For each place: its newest 28-day average, the same weeks a year ago, and if that is unusual.

    Unusual means outside the middle 80% of the place's own changes, and at least 10% away from
    last year. So a small, jumpy port needs a larger change. The past year does not count towards
    the usual range, or a slowdown of a few months would already pass for normal.
    """
    average, change, longer = signals.smooth(daily), signals.change(daily), signals.change(daily, years=3)
    rows = []
    for place in daily:
        day = average[place].last_valid_index()
        if day is None:
            continue
        now = change.at[day, place]
        before = change.loc[day - pd.Timedelta(days=4 * signals.YEAR): day - pd.Timedelta(days=signals.YEAR), place].dropna()
        low, high = before.quantile([0.1, 0.9]) if len(before) >= signals.YEAR else (float("nan"), float("nan"))
        if pd.isna(now) or pd.isna(low):
            state = UNKNOWN
        else:
            state = SLOWED if now < min(low, -0.10) else UP if now > max(high, 0.10) else NORMAL
        rows.append({
            "place": place, "state": state, "ships_per_day": average.at[day, place], "change_1_year": now,
            "usual_low": low, "usual_high": high, "change_3_years": longer.at[day, place], "as_of": day,
        })
    return pd.DataFrame(rows, columns=[
        "place", "state", "ships_per_day", "change_1_year", "usual_low", "usual_high", "change_3_years", "as_of",
    ])


def year_on_year(values: pd.Series) -> pd.Series:
    """Growth of reported figures against the period that ended a year earlier, within 10 days.

    The slack is for companies whose quarters end on a weekday, such as Costco.
    """
    now = values.dropna().sort_index().rename("now").rename_axis("day").reset_index()
    before = now.rename(columns={"now": "before"}).assign(day=now["day"] + pd.DateOffset(years=1))
    both = pd.merge_asof(now, before, on="day", direction="nearest", tolerance=pd.Timedelta(days=10)).set_index("day")
    return (both["now"] / both["before"].where(both["before"] > 0) - 1).dropna()  # growth from a loss means nothing


def pair(x: pd.Series, y: pd.Series, lag_days: int) -> pd.DataFrame:
    """Line up two series: y on each date, and x as it stood `lag_days` earlier.

    Two daily series are compared once a week, on Fridays. If one is quarterly, there is one
    pair per quarter, so repeating a figure cannot make the sample look larger than it is.
    """
    x, y = x.dropna().sort_index(), y.dropna().sort_index()
    if x.empty or y.empty:
        return pd.DataFrame(columns=["date", "x", "y"])
    lag = pd.Timedelta(days=lag_days)
    if _sparse(y):
        dates = y.index
    elif _sparse(x):
        dates = x.index + lag
    else:
        dates = pd.date_range(y.index[0], y.index[-1], freq="W-FRI")
    pairs = pd.DataFrame({
        "date": dates, "x": _value_at(x, dates - lag), "y": _value_at(y, dates),
    })
    return pairs.dropna(ignore_index=True)


def _sparse(series: pd.Series) -> bool:
    return len(series) > 1 and series.index.to_series().diff().median() > pd.Timedelta(days=7)


def _value_at(series: pd.Series, dates: pd.DatetimeIndex) -> list[float]:
    """The newest value on or before each date, unless it is older than a week (or a quarter)."""
    oldest = pd.Timedelta(days=92 if _sparse(series) else 7)
    positions = series.index.searchsorted(dates, side="right") - 1
    return [
        series.iloc[at] if at >= 0 and date - series.index[at] <= oldest else float("nan")
        for at, date in zip(positions, dates)
    ]
