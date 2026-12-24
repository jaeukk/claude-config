"""Root finding for the fit pipeline."""

from collections.abc import Callable


def bisect(
    f: Callable[[float], float],
    lo: float,
    hi: float,
    xtol: float = 1e-12,
    max_iter: int = 200,
) -> float:
    """Root of f in [lo, hi] by bisection.

    Parameters
    ----------
    f : callable
        Continuous function with f(lo) and f(hi) of opposite sign.
    lo, hi : float
        Bracket endpoints [same units as the root].
    xtol : float, optional
        Stop when the bracket is narrower than this [same units as the root].
    max_iter : int, optional
        Iteration cap; bisection halves the bracket each step.

    Returns
    -------
    float
        The root [same units as lo and hi].
    """
    for _ in range(max_iter):
        mid = 0.5 * (lo + hi)
        if hi - lo <= xtol:
            break
        if f(lo) * f(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return 0.5 * (lo + hi)
