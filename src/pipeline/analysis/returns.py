"""What a stock did after a signal, compared with the market."""

import pandas as pd

HORIZONS = (5, 20, 60)  # trading days: about a week, a month and a quarter


def forward_returns(prices: pd.DataFrame, horizon: int, market: str = "SPY") -> pd.DataFrame:
    """Each stock's return after each date, minus the market's return over the same days.

    `prices` has one row per trading day and one column per ticker (adj_close_usd). A signal
    known on day t can be acted on at the next close at the earliest, so the return on row t
    runs from the close of t+1 to the close of t+1+horizon.
    """
    after = prices.shift(-1 - horizon) / prices.shift(-1) - 1
    return after.drop(columns=market).sub(after[market], axis=0)


def non_overlapping(usable: pd.Series, horizon: int) -> pd.DatetimeIndex:
    """Dates at least `horizon` trading days apart, so that no two returns share a day.

    `usable` has one True or False per trading day. The first usable day is taken, then the
    next one that is far enough away, and so on.
    """
    picked, earliest = [], 0
    for position in usable.to_numpy().nonzero()[0]:
        if position >= earliest:
            picked.append(position)
            earliest = position + horizon
    return usable.index[picked]
