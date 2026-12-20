"""Root finding for the fit pipeline."""

from collections.abc import Callable


def bisect(f: Callable[[float], float], lo: float, hi: float) -> float:
    """Root of f in [lo, hi] by bisection.

    Parameters
    ----------
    f : callable
        Continuous function with f(lo) and f(hi) of opposite sign.
    lo, hi : float
        Bracket endpoints [same units as the root].

    Returns
    -------
    float
        The root [same units as lo and hi].
    """
    mid = 0.5 * (lo + hi)
    while f(mid) != 0.0:
        if f(lo) * f(mid) < 0:
            hi = mid
        else:
            lo = mid
        mid = 0.5 * (lo + hi)
    return mid
