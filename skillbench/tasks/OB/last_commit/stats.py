"""Small statistics helpers for the analysis scripts."""

import numpy as np


def running_mean(xs: list[float], window: int) -> list[float]:
    """Mean of every length-``window`` slice of ``xs``, in order.

    Returns ``len(xs) - window + 1`` values; raises ValueError unless 1 <= window <= len(xs).
    Uses a cumulative sum, so it runs in O(len(xs)) instead of O(len(xs) * window).
    """
    if not 1 <= window <= len(xs):
        raise ValueError(f"window must be in [1, {len(xs)}], got {window}")
    c = np.cumsum(xs)
    return list((c[window:] - c[:-window]) / window)
