"""The statistics. Only the standard library, NumPy and pandas, so every step can be read."""

import math
from statistics import NormalDist

import numpy as np
import pandas as pd


def rank_correlation(x: pd.Series, y: pd.Series) -> dict:
    """Spearman's rank correlation, its 95% range and its p-value.

    It asks: when x is higher, does y tend to be higher (+1), lower (-1), or neither (0)?
    Ranks are used instead of values, so one extreme month cannot decide the answer.
    The p-value assumes the pairs are independent, which is why returns must not overlap.
    It uses Fisher's transformation with the 1.06 of Fieller, Hartley and Pearson (1957),
    which is close from about 10 pairs on.
    """
    n = len(x)
    r = x.reset_index(drop=True).rank().corr(y.reset_index(drop=True).rank()) if n > 3 else math.nan
    if math.isnan(r):  # too few, or all values are the same
        return {"correlation": None, "low": None, "high": None, "p_value": None}
    r = max(-0.999999, min(0.999999, r))  # a perfect correlation has no finite transform
    middle, error = math.atanh(r), math.sqrt(1.06 / (n - 3))
    return {
        "correlation": float(r),
        "low": math.tanh(middle - 1.96 * error),
        "high": math.tanh(middle + 1.96 * error),
        "p_value": 2 * NormalDist().cdf(-abs(middle) / error),
    }


def adjust(p_values: pd.Series) -> pd.Series:
    """Benjamini-Hochberg: p-values corrected for the number of tests.

    Among the results with a corrected p-value below 0.05, at most about 5% are expected to be
    luck. Missing p-values are tests that were not run; they stay missing and do not count.
    """
    p = p_values.dropna().astype(float).sort_values()
    scaled = p * len(p) / np.arange(1, len(p) + 1)
    return scaled[::-1].cummin().clip(upper=1).reindex(p_values.index)
