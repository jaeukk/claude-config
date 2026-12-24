"""Sample a 2D Poisson pattern and save its structure factor S(k) along k_x."""

from pathlib import Path

import numpy as np
from numpy.typing import NDArray

HERE = Path(__file__).resolve().parent
SEED = 20261220
N_POINTS = 2000
N_K = 100


def structure_factor(points: NDArray, k: NDArray) -> NDArray:
    """Structure factor S(k) = |sum_j exp(-i k x_j)|^2 / N along k_x.

    Parameters
    ----------
    points : (N, 2) ndarray
        Positions in the unit square [box units].
    k : (M,) ndarray
        Wavenumbers along x [1/box units].

    Returns
    -------
    (M,) ndarray
        S(k), dimensionless.
    """
    phase = np.exp(-1j * np.outer(k, points[:, 0]))
    return np.abs(phase.sum(axis=1)) ** 2 / len(points)


if __name__ == "__main__":
    rng = np.random.default_rng(SEED)
    pts = rng.random((N_POINTS, 2))
    k = 2 * np.pi * np.arange(1, N_K + 1)
    np.save(
        HERE / "structure_factor.npy", np.column_stack([k, structure_factor(pts, k)])
    )
