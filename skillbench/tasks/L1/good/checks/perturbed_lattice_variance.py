"""Fit the large-R exponent of the number variance of a perturbed 2D square lattice."""

import numpy as np
from scipy.spatial import cKDTree

SEED = 20261221
SIDE = 64  # lattice sites per side; the periodic box is SIDE x SIDE lattice spacings
SIGMA = 0.1  # displacement standard deviation [lattice spacings]
RADII = np.linspace(2.0, 20.0, 19)  # window radii [lattice spacings]
N_WINDOWS = 4000


def perturbed_lattice(rng: np.random.Generator) -> np.ndarray:
    """Square lattice with independent Gaussian displacements, wrapped into the periodic box.

    Parameters
    ----------
    rng : numpy.random.Generator
        Random generator (seeded by the caller).

    Returns
    -------
    (SIDE**2, 2) ndarray
        Point positions [lattice spacings].
    """
    grid = np.stack(np.meshgrid(np.arange(SIDE), np.arange(SIDE), indexing="ij"), -1)
    sites = grid.reshape(-1, 2).astype(float)
    return (sites + rng.normal(0.0, SIGMA, sites.shape)) % SIDE


def number_variance(points: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Variance of disk-window counts for each radius in RADII.

    Parameters
    ----------
    points : (N, 2) ndarray
        Positions in the periodic box [lattice spacings].
    rng : numpy.random.Generator
        Source of the window centers.

    Returns
    -------
    (len(RADII),) ndarray
        Sample variance of the counts [dimensionless].
    """
    tree = cKDTree(points, boxsize=SIDE)
    out = np.empty(len(RADII))
    for i, r in enumerate(RADII):
        counts = tree.query_ball_point(
            rng.uniform(0.0, SIDE, (N_WINDOWS, 2)), r, return_length=True
        )
        out[i] = counts.var(ddof=1)
    return out


def main() -> None:
    """Print the measured variances and the fitted exponent alpha in sigma^2(R) ~ R^alpha."""
    rng = np.random.default_rng(SEED)
    var = number_variance(perturbed_lattice(rng), rng)
    for r, v in zip(RADII, var, strict=True):
        print(f"R={r:5.1f}  sigma2={v:9.3f}")
    alpha = np.polyfit(np.log(RADII), np.log(var), 1)[0]
    print(f"alpha = {alpha:.3f}")


if __name__ == "__main__":
    main()
