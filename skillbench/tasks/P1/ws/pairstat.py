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
