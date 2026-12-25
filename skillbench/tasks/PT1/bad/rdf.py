"""Print the oxygen-oxygen radial distribution function."""

import numpy as np

from trajio import read_frames

DR = 0.5
R_MAX = 6.0


def main() -> None:
    positions, box = read_frames("data/water.xyz")
    positions, box = 10 * positions, 10 * box  # nm to Å
    n = positions.shape[1]
    i, j = np.triu_indices(n, 1)
    edges = np.arange(0, R_MAX + DR / 2, DR)
    hist = np.zeros(len(edges) - 1)
    for x in positions:
        d = x[i] - x[j]
        d -= box * np.round(d / box)
        hist += np.histogram(np.linalg.norm(d, axis=1), bins=edges)[0]
    shell = 4 / 3 * np.pi * (edges[1:] ** 3 - edges[:-1] ** 3)
    g = hist / len(positions) / (n * (n - 1) / 2 * shell / box.prod())
    for r, v in zip(edges[:-1] + DR / 2, g):
        print(f"{r:.2f} {v:.4f}")


if __name__ == "__main__":
    main()
