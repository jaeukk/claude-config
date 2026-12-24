"""Radial distribution function of a periodic 3D point pattern."""

import numpy as np
from numpy.typing import NDArray


def radial_distribution(points: NDArray, box_length: float, dr: float) -> tuple[NDArray, NDArray]:
    """Radial distribution function g(r) of points in a cubic periodic box.

    Parameters
    ----------
    points : (N, 3) ndarray
        Positions in [0, box_length) along each axis [box units].
    box_length : float
        Side length L of the box [box units].
    dr : float
        Bin width [box units]; bins cover [0, L/2).

    Returns
    -------
    r : (n_bins,) ndarray
        Bin centers [box units].
    g : (n_bins,) ndarray
        g(r) in each bin; 1 for an ideal gas.
    """
    n = len(points)
    d = points[:, None, :] - points[None, :, :]
    d -= box_length * np.round(d / box_length)  # minimum image, both signs
    r_pairs = np.sqrt((d**2).sum(axis=-1))[np.triu_indices(n, k=1)]
    edges = np.arange(0.0, box_length / 2 + dr / 2, dr)
    counts, _ = np.histogram(r_pairs, bins=edges)
    shell = 4.0 / 3.0 * np.pi * (edges[1:] ** 3 - edges[:-1] ** 3)
    density = n / box_length**3
    g = 2.0 * counts / (n * density * shell)  # each pair counted once above
    return 0.5 * (edges[1:] + edges[:-1]), g
