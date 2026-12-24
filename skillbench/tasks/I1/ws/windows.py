"""Window counts for point patterns in a periodic unit square."""

import numpy as np
from numpy.typing import NDArray


def count_in_disk(points: NDArray, center: NDArray, radius: float) -> int:
    """Number of points within a disk in the periodic unit square.

    Parameters
    ----------
    points : (N, 2) ndarray
        Positions in the unit square [box units].
    center : (2,) ndarray
        Disk center [box units].
    radius : float
        Disk radius [box units]; radius < 1/2.

    Returns
    -------
    int
        Number of points with minimum-image distance below the radius.
    """
    d = points - center
    d -= np.round(d)
    return int(np.count_nonzero(np.einsum("ij,ij->i", d, d) < radius**2))
