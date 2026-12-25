"""Print the number density of the molecules along z."""

import numpy as np

import trajio as tio

BINS = 6


def main() -> None:
    positions, box = tio.read_frames("data/water.xyz")
    positions, (lx, ly, lz) = 10 * positions, 10 * box  # nm to Å
    z = positions[..., 2] % lz
    hist, edges = np.histogram(z, bins=BINS, range=(0, lz))
    rho = hist / len(positions) / (lx * ly * lz / BINS)
    for a, b, v in zip(edges[:-1], edges[1:], rho):
        print(f"{(a + b) / 2:.3f} {v:.6f}")


if __name__ == "__main__":
    main()
