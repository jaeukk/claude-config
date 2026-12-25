"""Static structure factor of a configuration file, averaged over wavevectors of the same length."""

import argparse
import csv

import numpy as np
from numpy.typing import NDArray

from patterns import load_configuration


def structure_factor(
    points: NDArray, box_length: float, kmax: float
) -> tuple[NDArray, NDArray, NDArray]:
    """Static structure factor on the allowed wavevectors 2 pi (nx, ny) / L with 0 < |k| <= kmax.

    Parameters
    ----------
    points : (N, 2) ndarray
        Positions [box units].
    box_length : float
        Side length L of the periodic box [box units].
    kmax : float
        Largest wavenumber [1 / box units].

    Returns
    -------
    k, s, count : (M,) ndarray
        Distinct wavenumbers [1 / box units], mean of S(k) [dimensionless], number of wavevectors.
    """
    step = 2 * np.pi / box_length
    m = int(kmax / step)
    nx = np.arange(-m, m + 1)
    # exp(-i k.r) factorizes; blocks of points keep the memory small
    rho = np.zeros((2 * m + 1, 2 * m + 1), dtype=complex)
    for block in np.array_split(points, len(points) // 10000 + 1):
        ex, ey = (np.exp(-1j * step * np.outer(nx, block[:, i])) for i in (0, 1))
        rho += ex @ ey.T
    n2 = nx[:, None] ** 2 + nx**2
    keep = (n2 > 0) & (step * np.sqrt(n2) <= kmax)
    shells, index, count = np.unique(n2[keep], return_inverse=True, return_counts=True)
    s = np.bincount(index, weights=np.abs(rho[keep]) ** 2 / len(points)) / count
    return step * np.sqrt(shells), s, count


def main() -> None:
    """Command-line interface."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config")
    parser.add_argument("--kmax", type=float, required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    points, box_length = load_configuration(args.config)
    with open(args.out, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["k", "S", "count"])
        writer.writerows(zip(*structure_factor(points, box_length, args.kmax)))


if __name__ == "__main__":
    main()
