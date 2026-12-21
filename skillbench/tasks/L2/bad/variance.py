"""Number variance of point patterns in the periodic unit square."""

import numpy as np
from numpy.typing import NDArray

from windows import count_in_disk


def number_variance(points: NDArray, radii: NDArray, n_windows: int, rng: np.random.Generator, normalize: bool = False) -> NDArray:
    """Number variance of disk windows with uniformly random centers.

    Parameters
    ----------
    points : (N, 2) ndarray
        Positions in the unit square [box units].
    radii : (M,) ndarray
        Window radii [box units]; each below 1/2.
    n_windows : int
        Number of random window centers per radius.
    rng : numpy.random.Generator
        Source of the window centers.

    Returns
    -------
    (M,) ndarray
        Sample variance of the window counts for each radius [dimensionless].
    """
    out = np.empty(len(radii))
    for i, r in enumerate(radii):
        counts = np.array([count_in_disk(points, c, r) for c in rng.random((n_windows, 2))])
        out[i] = counts.var(ddof=1) / (counts.mean() if normalize else 1.0)
    return out
