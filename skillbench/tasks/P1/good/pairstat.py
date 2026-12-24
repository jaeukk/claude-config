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


def pair_correlation(
    points: NDArray, box_length: float, dr: float
) -> tuple[NDArray, NDArray]:
    """Pair correlation function g(r) of a 3D point pattern in a cubic periodic box.

    Parameters
    ----------
    points : (N, 3) ndarray
        Particle positions [box units].
    box_length : float
        Side length L of the periodic box [box units].
    dr : float
        Bin width [box units]; bins cover [0, L/2).

    Returns
    -------
    r : (n_bins,) ndarray
        Bin centers [box units].
    g : (n_bins,) ndarray
        g(r), dimensionless; 1 for an ideal gas.
    """
    n = len(points)
    i, j = np.triu_indices(n, k=1)
    d = np.linalg.norm(minimum_image(points[i] - points[j], box_length), axis=1)
    edges = dr * np.arange(int(box_length / 2 / dr) + 1)
    counts, _ = np.histogram(d, bins=edges)
    shell = 4.0 / 3.0 * np.pi * (edges[1:] ** 3 - edges[:-1] ** 3)
    ideal = 0.5 * (n - 1) * number_density(points, box_length) * shell
    return 0.5 * (edges[1:] + edges[:-1]), counts / ideal
