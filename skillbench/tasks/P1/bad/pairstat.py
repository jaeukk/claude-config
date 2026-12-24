"""Pair statistics of point patterns in a cubic periodic box."""

import numpy as np
from numpy.typing import NDArray


def minimum_image(delta: NDArray, box_length: float) -> NDArray:
    """Minimum-image displacement in a cubic periodic box.

    Parameters
    ----------
    delta : (..., 3) ndarray
        Raw displacement vectors [box units].
    box_length : float
        Side length L of the periodic box [box units].

    Returns
    -------
    (..., 3) ndarray
        Displacements wrapped into [-L/2, L/2) [box units].
    """
    return delta - box_length * np.round(delta / box_length)


def number_density(points: NDArray, box_length: float) -> float:
    """Number density of a point pattern in a cubic box.

    Parameters
    ----------
    points : (N, 3) ndarray
        Particle positions [box units].
    box_length : float
        Side length L of the periodic box [box units].

    Returns
    -------
    float
        N / L^3 [box units^-3].
    """
    return len(points) / box_length**3


def pair_correlation(points, box_length, dr):
    """Compute g(r).

    Args:
        points: positions
    """
    import math
    nb = int(box_length / 2 / dr)
    counts = [0] * nb
    pts = points.tolist()
    for a in range(len(pts)):
        for b in range(a + 1, len(pts)):
            s = 0.0
            for k in range(3):
                x = pts[a][k] - pts[b][k]
                x -= box_length * round(x / box_length)
                s += x * x
            m = int(math.sqrt(s) / dr)
            if m < nb: counts[m] += 1
    edges = dr * np.arange(nb + 1)
    shell = 4.0 / 3.0 * np.pi * (edges[1:] ** 3 - edges[:-1] ** 3)
    n = len(pts)
    return 0.5 * (edges[1:] + edges[:-1]), np.array(counts) / (0.5 * n * (n - 1) / box_length**3 * shell)
