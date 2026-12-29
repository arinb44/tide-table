"""The price matrix: what a stock or an industry could cost 5, 20 and 60 trading days ahead.

price_matrix(conn) returns everything as pandas tables. It needs no dashboard.

The method is one ridge regression per horizon, shared by all stocks. A ridge regression is a
weighted sum of the inputs whose weights are pulled towards zero, and zero means "no change".
How hard it pulls is chosen on older data only, and "all the way" is always one of the choices.

Everything walks forward. A forecast for day t uses weights that were fitted on returns that had
completely ended before day t, and inputs that were public by the end of day t.

Which return is meant. Something known at the end of day t can be acted on at the close of t+1
at the earliest, so the regression learns, and the backtest measures, the return from the close
of t+1 to the close of t+1+horizon. The price shown is the last close times (1 + that return):
the same number of trading days, but counted from the last close, because tomorrow's is unknown.
So nobody gets credit for the first night's move, which can already contain the news.

Returns include dividends (adj_close_usd), while the last price is the one people see (close_usd).
A share that pays a dividend on the way will therefore trade lower than shown, by that dividend.
"""

from functools import cache
from math import lgamma

import numpy as np
import pandas as pd
import psycopg

from pipeline.analysis import read, stats
from pipeline.analysis.lead_lag import ALPHA, all_signals
from pipeline.analysis.returns import HORIZONS, forward_returns, non_overlapping
from pipeline.config import load_commodities, load_companies

LOCKED_FROM = pd.Timestamp("2026-01-01")  # looked at only after the method was fixed

VOLATILITY = 60  # trading days whose daily moves give the size of a normal move; as long as the longest horizon
MIN_TRAINING = 500  # trading days, two years, before the first forecast
REFIT = 20  # trading days between two fits, about a month
PENALTIES = (np.inf, 10.0, 1.0, 0.1)  # infinite is "no change"; 1 halves the weight of an input, 0.1 takes off a tenth
CLIP = 3.0  # standard deviations; one extreme month must not decide a forecast
RANGE = (0.1, 0.9)  # 8 of 10 outcomes should be inside
SHORTEST_BLOCK = 20  # trading days; signals move slowly, so also weekly returns are judged a month at a time
MIN_BLOCKS = 6  # with fewer, no interval is calculated

# The inputs, chosen before the first backtest. Each is the same for a cheap and an expensive share.
INPUTS = {
    "average": "Shares have risen on average, so a constant is an input too. It is pulled to zero like the others.",
    "momentum": "Return of the last 12 months without the last one: winners have tended to go on winning.",
    "last_month": "Return of the last month: sharp moves have tended to reverse a little.",
    "volume": "Dollars traded in the last month against the last year: unusual attention.",
    "ships": "Ships at the ports and straits the company is linked to, against a year before: goods on their way.",
    "views": "Wikipedia page views against a year before: interest in the brand.",
    "online_sales": "US online retail sales against a year before, for companies that sell to or deliver to consumers.",
    "revenue": "The company's own revenue of the newest filed quarter against a year before.",
    "fuel": "Oil and diesel against a year before: a cost of moving goods.",
    "materials": "The other followed commodities against a year before: a cost of making goods.",
}

NOTES = [
    "The forecast is calculated from past patterns. It is not advice, and past accuracy does not promise future accuracy.",
    "Skill compares the squared errors with those of “no change”: 0 is no better, 1 is perfect, below 0 is worse.",
    f"The model's forecast is shown only where its skill is above zero, its 95% interval excludes zero, and the p-value"
    f" corrected for all cells of the matrix (Benjamini-Hochberg) is below {ALPHA:.0%}. Elsewhere the centre is “no change”.",
    "Intervals and p-values come from a t-test on blocks of days, each a month or twice the horizon, whichever is longer, because"
    " returns that overlap say much the same. At 60 days there are fewer than 20 separate returns, so only a very strong pattern could show.",
    "The range should contain 8 of 10 outcomes. Its width is the share's own recent volatility times the spread of all"
    " past errors in the training window. Coverage is that of the range the cell shows.",
    "Returns count from the close of the day after the forecast, and include dividends.",
    "An industry is an equal-weight basket, rebalanced every day, and 100 on its first day. Its forecast is the average of its"
    " members'. Ocean shipping is Matson alone until ZIM's second trading day in January 2021.",
    "A missing input counts as its average, so it moves the forecast neither way. Ship data was not public before"
    " 15 November 2023, so ships say nothing in earlier forecasts. ZIM files no quarterly figures.",
    "Container ships are not an input of their own: that series was public only from the end of 2024. They are part of all ships.",
    "Left out: news reports of conflicts, because they start in January 2026.",
    "Left out: storms and other disruptions, because there is no record of what was known when.",
    "Left out: trade between countries, because it is yearly and gives too few points.",
    "Ship counts, online sales and monthly prices that were loaded at the start are today's corrected versions, not the ones first published.",
    "The companies, their links to ports and the inputs were chosen in 2026, so there is hindsight in the choice.",
    f"The scores end before {LOCKED_FROM:%-d %B %Y}. Forecasts from then on are scored separately.",
]

CELL = ["name", "kind", "horizon"]
FORECASTS = [*CELL, "as_of", "last_date", "last", "centre", "low", "high", "uses_model", "reason"]
SCORES = [*CELL, "samples", "separate_samples", "skill", "skill_low", "skill_high", "p_corrected", "coverage", "uses_model", "first_date", "last_date"]
PREDICTIONS = [*CELL, "date", "outcome_date", "predicted", "low", "high", "low_unchanged", "high_unchanged", "actual"]


def price_matrix(conn: psycopg.Connection) -> dict:
    """The tables forecasts, scores and predictions, and the notes.

    predictions has the model's return with its range (low, high), and the range around "no
    change" (low_unchanged, high_unchanged). actual is missing while the outcome is still open.
    In forecasts, last_date is the day of the last price. It is before as_of when a price is late.
    """
    industry = {company.ticker: company.industry for company in load_companies()}
    prices, close, inputs = read_data(conn, list(industry))
    levels = with_baskets(prices, industry)
    predictions = backtest(levels, inputs, industry)
    kinds = {name: "stock" if name in industry else "industry" for name in levels}
    cells = pd.DataFrame([(name, kind, horizon) for name, kind in kinds.items() for horizon in HORIZONS], columns=CELL)
    scores = cells.merge(score(predictions), "left", CELL)
    scores["uses_model"] = scores["uses_model"].eq(True)
    scores[["samples", "separate_samples"]] = scores[["samples", "separate_samples"]].fillna(0).astype(int)
    last = levels.assign(**close).ffill(limit=5).tail(1)
    dates = {ticker: close[ticker].last_valid_index() for ticker in close}
    for name in set(industry.values()):  # an index is as old as its latest member
        days = [prices[ticker].last_valid_index() for ticker in prices if industry[ticker] == name]
        dates[name] = min((day for day in days if day is not None), default=None)
    return {"forecasts": _forecasts(scores, predictions, last, dates), "scores": scores, "predictions": predictions, "notes": NOTES}


def _forecasts(scores: pd.DataFrame, predictions: pd.DataFrame, last: pd.DataFrame, dates: dict) -> pd.DataFrame:
    """The newest prediction of every cell as prices."""
    as_of = last.index[0] if len(last) else pd.NaT
    newest = predictions[predictions["date"] == as_of]
    table = scores[[*CELL, "uses_model"]].merge(newest.drop(columns="kind"), "left", ["name", "horizon"])
    table["as_of"] = as_of
    table["last"] = table["name"].map(last.iloc[0] if len(last) else {}).astype(float)
    table["last_date"] = pd.to_datetime(table["name"].map(dates))
    use = table["uses_model"]
    known = table["predicted"].notna()
    table["centre"] = table["last"] * (1 + table["predicted"].where(use, 0)).where(known)
    for side in ("low", "high"):
        table[side] = table["last"] * (1 + table[side].where(use, table[f"{side}_unchanged"]))
    table["reason"] = None
    table.loc[~known, "reason"] = f"Too little price history: about {MIN_TRAINING + VOLATILITY} trading days are needed."
    table.loc[table["last"].isna(), "reason"] = "No price stored for the newest day."
    return table[FORECASTS]


def read_data(conn: psycopg.Connection, tickers: list[str]) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, pd.DataFrame]]:
    """Total-return prices, traded prices, and the inputs from outside the price. One row per trading day, one column per ticker."""
    prices, close, volume = (_prices(conn, metric, tickers) for metric in ("adj_close_usd", "close_usd", "volume_shares"))
    dates = prices.index
    if dates.empty:
        return prices, close, {}
    close, volume = close.reindex(dates), volume.reindex(dates)
    signals = {name: table.reindex(columns=tickers) for mode, name, table in all_signals(conn, dates) if mode == "strict"}
    ships = [signals["Linked ports, all ships"], signals["Linked chokepoints, all ships"]]
    dollars = close * volume  # a split changes the number of shares, not the dollars
    revenue = read.versions(conn, "sec_edgar", "revenue_quarter_usd", tickers)
    oil, others = set(), set()
    for commodity in load_commodities():
        (oil if commodity.group == "oil" else others).add(commodity.prices[0])  # the best one; two may share it
    everyone = np.ones((1, len(tickers)))
    changes = {
        "ships": sum(table.fillna(0) for table in ships) / sum(table.notna() for table in ships).replace(0, np.nan),
        "views": signals["Wikipedia page views"],
        "online_sales": signals["US online retail sales"].ffill(limit=100),  # one value per release, which are a quarter apart
        # A fourth quarter is only in the yearly figure, so the third has to last until spring.
        "revenue": pd.DataFrame({ticker: yearly_change(revenue[revenue["entity"] == ticker], dates, 250) for ticker in tickers}),
        "fuel": _commodities(conn, oil, dates).to_numpy()[:, None] * everyone,
        "materials": _commodities(conn, others, dates).to_numpy()[:, None] * everyone,
    }
    inputs = {name: pd.DataFrame(change, index=dates, columns=tickers) for name, change in changes.items()}
    inputs = {name: np.log1p(change.where(change > -1)) for name, change in inputs.items()}  # +100% is as far from 0 as -50%
    average = dollars.rolling(250, min_periods=200).mean()
    inputs["volume"] = np.log((dollars.rolling(20, min_periods=15).mean() / average).where(lambda ratio: ratio > 0))
    return prices, close, inputs


def _prices(conn: psycopg.Connection, metric: str, tickers: list[str]) -> pd.DataFrame:
    """The version published on the day itself. A later correction was not known then, so it is not used."""
    versions = read.versions(conn, "yahoo", metric, tickers)
    versions = versions[versions["available_date"] == versions["observed_date"]]
    return versions.pivot(index="observed_date", columns="entity", values="value").reindex(columns=tickers)


def _commodities(conn: psycopg.Connection, prices: set, dates: pd.DatetimeIndex) -> pd.Series:
    """The average change of several commodity prices against a year before."""
    changes = [
        yearly_change(read.versions(conn, price.source, price.metric, [price.entity]), dates, 100)
        for price in sorted(prices, key=lambda price: price.entity)
    ]
    return pd.concat(changes, axis=1).mean(axis=1)


def yearly_change(versions: pd.DataFrame, dates: pd.DatetimeIndex, oldest: int) -> pd.Series:
    """The newest value known on each date against the one a year before it, for one daily, monthly or quarterly series.

    Missing when the newest value describes a day more than `oldest` days back. For futures this
    compares two next contracts a year apart, which is not a return across a change of contract.
    """
    versions = versions.sort_values(["observed_date", "available_date"])
    observed, available, value = (versions[column].to_numpy() for column in ("observed_date", "available_date", "value"))
    day = np.timedelta64(1, "D")
    out = pd.Series(np.nan, index=dates)
    for i, date in enumerate(dates.to_numpy()):
        known = np.flatnonzero(available <= date)
        if not len(known) or date - observed[known[-1]] > oldest * day:
            continue
        # 360 to 380 days: a month's end can move by a day, and the end of a year of 52 or 53 weeks by a week.
        ago = (observed[known[-1]] - observed[known]) / day
        before = known[(ago >= 360) & (ago <= 380)]
        if len(before) and value[before[-1]] > 0:
            out.iloc[i] = value[known[-1]] / value[before[-1]] - 1
    return out


def with_baskets(prices: pd.DataFrame, industry: dict[str, str | None]) -> pd.DataFrame:
    """The prices, and one index per industry that is 100 on the first day and earns its members' average return.

    A member listed later joins with its first return, which is on its second day. So its arrival
    moves nothing, and until then the index is the average of the others.
    """
    prices = prices.ffill(limit=5)
    returns = prices.pct_change(fill_method=None)
    levels = prices.copy()
    for name in dict.fromkeys(filter(None, industry.values())):
        members = [ticker for ticker in prices if industry[ticker] == name]
        started = prices[members].notna().any(axis=1).cummax()
        levels[name] = (100 * (1 + returns[members].mean(axis=1).fillna(0)).cumprod()).where(started)
    return levels


def backtest(levels: pd.DataFrame, inputs: dict[str, pd.DataFrame], industry: dict[str, str | None]) -> pd.DataFrame:
    """What the model would have said on every day, for every stock and industry. The newest day is the forecast.

    `levels` comes from with_baskets, `inputs` from read_data: one row per trading day, one column per ticker.
    """
    stocks = [name for name in levels if name in industry]
    members = [[i] if name in industry else [j for j, stock in enumerate(stocks) if industry[stock] == name] for i, name in enumerate(levels)]
    returns = levels.pct_change(fill_method=None)
    volatility = returns.rolling(VOLATILITY).std().where(lambda size: size > 0)
    normal = volatility[stocks]
    own = {  # in units of a normal move over the same time
        "momentum": (levels[stocks].shift(20) / levels[stocks].shift(250) - 1) / (normal * 230**0.5),
        "last_month": (levels[stocks] / levels[stocks].shift(20) - 1) / (normal * 20**0.5),
    }
    x = np.stack([table[stocks].to_numpy(float) for table in (own | inputs).values()], axis=2)
    begin = volatility.isna().all(axis=1).cummin().sum()  # the days before the first volatility
    frames = []
    for horizon in HORIZONS:
        scale = volatility.to_numpy() * horizon**0.5
        flat = levels.assign(flat=1.0)  # compared with something that never moves: the plain return
        actual = forward_returns(flat, horizon, "flat").to_numpy()
        moves = actual / scale
        out = np.full((5, *actual.shape), np.nan)
        # shortcut: weights stay up to REFIT days old; refit daily if a fresher fit ever matters.
        for start in range(begin + MIN_TRAINING + horizon + 1, len(levels), REFIT):
            past = slice(begin, start - 1 - horizon)  # the last one's return ended the day before `start`
            now = slice(start, start + REFIT)
            weights = fit(x[past], moves[past, : len(stocks)], horizon)
            said = _to_names(predict(x[past], weights) * scale[past, : len(stocks)], members)
            errors = (actual[past] - said) / scale[past]
            centre = _to_names(predict(x[now], weights) * scale[now, : len(stocks)], members)
            low, high = np.nanquantile(errors, RANGE)
            low_unchanged, high_unchanged = np.nanquantile(moves[past], RANGE)
            out[:, now] = (centre, centre + low * scale[now], centre + high * scale[now], low_unchanged * scale[now], high_unchanged * scale[now])
        ends = pd.Series(levels.index).shift(-1 - horizon)
        frames.append(pd.DataFrame({
            "name": np.tile(levels.columns, len(levels)),
            "kind": np.tile(["stock" if name in industry else "industry" for name in levels], len(levels)),
            "horizon": horizon,
            "date": np.repeat(levels.index, levels.shape[1]), "outcome_date": np.repeat(ends.to_numpy(), levels.shape[1]),
            **dict(zip(PREDICTIONS[5:10], (values.ravel() for values in out))), "actual": actual.ravel(),
        }))
    return pd.concat(frames)[PREDICTIONS].dropna(subset=["predicted", "low_unchanged"]).reset_index(drop=True)


def _to_names(stocks: np.ndarray, members: list[list[int]]) -> np.ndarray:
    """A column per stock and industry; an industry's is the average of its members'."""
    return np.stack([_mean(stocks[:, columns], 1) for columns in members], axis=1)


def _mean(values: np.ndarray, axis: int) -> np.ndarray:
    """The mean of what is there; missing where nothing is."""
    have = ~np.isnan(values)
    count = have.sum(axis=axis)
    return np.where(count, np.where(have, values, 0).sum(axis=axis) / np.maximum(count, 1), np.nan)


def fit(x: np.ndarray, y: np.ndarray, horizon: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The centre and spread of each input, and the weights. All from the window given.

    `x` has the shape days, stocks, inputs, and `y` days, stocks. The penalty is the one with the
    smallest error on the later half of the window: three stretches in turn, each forecast by a
    fit on returns that ended before it began.
    """
    cuts = np.linspace(len(x) / 2, len(x), 4).astype(int)
    errors = np.zeros(len(PENALTIES))
    for cut, end in zip(cuts, cuts[1:]):
        for i, weights in enumerate(_ridge(x[: cut - 1 - horizon], y[: cut - 1 - horizon])):
            errors[i] += np.nansum((y[cut:end] - predict(x[cut:end], weights)) ** 2)
    return _ridge(x, y)[int(errors.argmin())]  # "no change" comes first, so it wins a tie


def _ridge(x: np.ndarray, y: np.ndarray) -> list[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """One fit per penalty."""
    rows = ~np.isnan(y)
    x, y = x[rows], y[rows]
    centre = _mean(x, 0)
    spread = _mean((x - centre) ** 2, 0) ** 0.5
    spread = np.where(spread > 1e-9, spread, np.inf)  # an input that never changed, or was never there, says nothing
    ready = _ready(x, centre, spread)
    square, product, unit = ready.T @ ready / max(len(y), 1), ready.T @ y / max(len(y), 1), np.eye(ready.shape[1])
    return [
        (centre, spread, np.zeros(len(unit)) if np.isinf(penalty) else np.linalg.solve(square + penalty * unit, product))
        for penalty in PENALTIES
    ]


def predict(x: np.ndarray, weights: tuple[np.ndarray, np.ndarray, np.ndarray]) -> np.ndarray:
    """The forecast in units of a normal move over the horizon."""
    centre, spread, weight = weights
    return _ready(x, centre, spread) @ weight


def _ready(x: np.ndarray, centre: np.ndarray, spread: np.ndarray) -> np.ndarray:
    """The inputs on one scale, with the constant first. A missing one becomes 0, its average."""
    scaled = np.clip(np.nan_to_num((x - centre) / spread), -CLIP, CLIP)
    return np.concatenate([np.ones((*x.shape[:-1], 1)), scaled], axis=-1)


def score(predictions: pd.DataFrame, locked: bool = False) -> pd.DataFrame:
    """How good the predictions were, one row per cell. Corrected for all cells that are given.

    Only outcomes that ended before LOCKED_FROM count. With locked=True, only predictions made
    from that day on. Those made before it that ended after it are in neither. Whether a cell uses
    the model is always decided by the outcomes before LOCKED_FROM.
    """
    chosen = predictions["date"] >= LOCKED_FROM if locked else predictions["outcome_date"] < LOCKED_FROM
    rows = []
    for cell, group in predictions[chosen & predictions["actual"].notna()].groupby(CELL, sort=False):
        horizon, actual = cell[2], group["actual"].to_numpy()
        unchanged = actual**2
        gain = unchanged - (actual - group["predicted"].to_numpy()) ** 2
        separate = len(non_overlapping(pd.Series(True, index=group["date"]), horizon))
        low, high, p_value = _interval(gain, unchanged, max(2 * horizon, SHORTEST_BLOCK))
        rows.append({
            **dict(zip(CELL, cell)), "samples": len(group), "separate_samples": separate,
            "skill": gain.sum() / unchanged.sum() if unchanged.any() else np.nan, "skill_low": low, "skill_high": high, "p_value": p_value,
            "inside": group["actual"].between(group["low"], group["high"]).mean(),
            "inside_unchanged": group["actual"].between(group["low_unchanged"], group["high_unchanged"]).mean(),
            "first_date": group["date"].min(), "last_date": group["date"].max(),
        })
    if not rows:
        return pd.DataFrame(columns=SCORES)
    scores = pd.DataFrame(rows)
    scores["p_corrected"] = stats.adjust(scores["p_value"])
    scores["uses_model"] = (scores["skill_low"] > 0) & (scores["p_corrected"] < ALPHA)
    if locked:  # which range is shown was decided before
        scores["uses_model"] = scores[CELL].merge(score(predictions), "left", CELL)["uses_model"].eq(True)
    scores["coverage"] = scores["inside"].where(scores["uses_model"], scores["inside_unchanged"])
    return scores[SCORES]


def _interval(gain: np.ndarray, unchanged: np.ndarray, block: int) -> tuple[float, float, float]:
    """The 95% interval of the skill and its two-sided p-value. Missing with fewer than MIN_BLOCKS blocks.

    Each block of days gives one number: how much squared error the model saved. Blocks of twice the
    horizon are nearly independent, so an ordinary t-test on them allows for the overlap of daily returns.
    """
    blocks = len(gain) // block
    if blocks < MIN_BLOCKS or not unchanged.any():
        return (np.nan,) * 3
    starts = np.linspace(0, len(gain), blocks, endpoint=False).astype(int)
    saved, base = np.add.reduceat(gain, starts), np.add.reduceat(unchanged, starts)
    skill = saved.sum() / base.sum()
    error = np.sqrt(((saved - skill * base) ** 2).sum() * blocks / (blocks - 1)) / base.sum()
    if error == 0:  # the model said "no change" every day
        return (np.nan,) * 3
    values, tail = _student(blocks - 1)
    width = np.interp(-0.025, -tail, values) * error
    return skill - width, skill + width, 2 * np.interp(abs(skill) / error, values, tail)


@cache
def _student(freedom: int) -> tuple[np.ndarray, np.ndarray]:
    """Student's t distribution: a grid of values and the chance of exceeding each. NumPy has no function for it."""
    values = np.linspace(0, 100, 20_001)
    log_scale = lgamma((freedom + 1) / 2) - lgamma(freedom / 2) - 0.5 * np.log(freedom * np.pi)
    density = np.exp(log_scale - (freedom + 1) / 2 * np.log1p(values**2 / freedom))
    below = np.concatenate([[0], np.cumsum((density[1:] + density[:-1]) / 2 * np.diff(values))])
    return values, np.maximum(0.5 - below, 0)
