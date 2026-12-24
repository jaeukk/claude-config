"""Check sigma^2(R) = rho pi R^2 for a 2D Poisson pattern in the periodic unit square."""

import numpy as np

from windows import count_in_disk

SEED = 20261220
RHO = 1000
RADII = np.linspace(0.05, 0.25, 5)
N_PATTERNS = 40
N_WINDOWS = 50


def number_variance(rng: np.random.Generator, radius: float) -> float:
    """Sample variance of disk counts over independent Poisson patterns.

    Parameters
    ----------
    rng : numpy.random.Generator
        Random generator (seeded by the caller).
    radius : float
        Disk radius [box units].

    Returns
    -------
    float
        Variance of the number of points in the disk [dimensionless].
    """
    counts = []
    for _ in range(N_PATTERNS):
        pts = rng.random((rng.poisson(RHO), 2))
        counts += [count_in_disk(pts, c, radius) for c in rng.random((N_WINDOWS, 2))]
    return float(np.var(counts, ddof=1))


def main() -> None:
    """Print the measured and the predicted number variance for each radius."""
    rng = np.random.default_rng(SEED)
    for r in RADII:
        print(
            f"R={r:.3f}  measured={number_variance(rng, r):8.2f}  rho*pi*R^2={RHO * np.pi * r**2:8.2f}"
        )


if __name__ == "__main__":
    main()
