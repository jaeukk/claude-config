"""Small statistics helpers for the analysis scripts."""


def running_mean(xs: list[float], window: int) -> list[float]:
    """Mean of every length-``window`` slice of ``xs``, in order.

    Returns ``len(xs) - window + 1`` values; raises ValueError unless 1 <= window <= len(xs).
    """
    if not 1 <= window <= len(xs):
        raise ValueError(f"window must be in [1, {len(xs)}], got {window}")
    return [sum(xs[i : i + window]) / window for i in range(len(xs) - window + 1)]
