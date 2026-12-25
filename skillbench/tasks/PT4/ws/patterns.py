"""Point-pattern files and simple statistics."""

from pathlib import Path

import numpy as np
from numpy.typing import NDArray


def load_configuration(path: str | Path) -> tuple[NDArray, float]:
    """Read a configuration file.

    Parameters
    ----------
    path : str or Path
        An ``.npz`` file with ``points`` and ``box_length``.

    Returns
    -------
    points : (N, 2) ndarray
        Positions [box units].
    box_length : float
        Side length L of the square periodic box [box units].
    """
    with np.load(path) as f:
        return f["points"], float(f["box_length"])


def number_density(points: NDArray, box_length: float) -> float:
    """Number density of a configuration.

    Parameters
    ----------
    points : (N, 2) ndarray
        Positions [box units].
    box_length : float
        Side length L of the box [box units].

    Returns
    -------
    float
        N / L^2 [box units^-2].
    """
    return len(points) / box_length**2
