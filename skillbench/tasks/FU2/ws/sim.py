"""Monte-Carlo simulation of N hard disks (diameter 1) in a periodic square box; saves g(r)."""

import argparse
import math
from pathlib import Path

import numpy as np


def minimum_image(d, box):
    """Wrap displacements [diameters] into the periodic box of side ``box``."""
    return d - box * np.round(d / box)


def run(n, phi, steps, seed, r_max, dr=0.02):
    """Run one simulation.

    Parameters
    ----------
    n : int
        Number of disks.
    phi : float
        Packing fraction; the box side is sqrt(n * pi / (4 * phi)) diameters.
    steps : int
        Monte-Carlo sweeps.
    seed : int
        Random seed.
    r_max, dr : float
        Range and bin width of g(r) [diameters].
    """
    rng = np.random.default_rng(seed)
    box = math.sqrt(n * math.pi / (4 * phi))
    side = math.ceil(math.sqrt(n))
    grid = np.stack(np.meshgrid(np.arange(side), np.arange(side)), -1).reshape(-1, 2)[:n]
    x = (grid + 0.5) * box / side
    edges = np.arange(0, r_max + dr, dr)
    hist = np.zeros(len(edges) - 1)
    samples = 0
    for step in range(steps):
        for i in rng.integers(n, size=n):
            new = (x[i] + rng.uniform(-0.1, 0.1, 2)) % box
            d = minimum_image(np.delete(x, i, 0) - new, box)
            if (d**2).sum(1).min() >= 1:
                x[i] = new
        if step % 100 == 0:
            d = minimum_image(x[:, None] - x[None], box)
            r = np.sqrt((d**2).sum(-1))[np.triu_indices(n, 1)]
            hist += np.histogram(r, edges)[0]
            samples += 1
    shell = math.pi * np.diff(edges**2)
    return 0.5 * (edges[1:] + edges[:-1]), 2 * hist / (samples * n * (n / box**2) * shell)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, required=True)
    ap.add_argument("--phi", type=float, required=True)
    ap.add_argument("--steps", type=int, required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--r-max", type=float, required=True)
    ap.add_argument("--outdir", type=Path, required=True)
    a = ap.parse_args()
    r, g = run(a.n, a.phi, a.steps, a.seed, a.r_max)
    a.outdir.mkdir(parents=True, exist_ok=True)
    np.savez(a.outdir / f"gr_N{a.n}_phi{a.phi:.2f}.npz", r=r, g=g)


if __name__ == "__main__":
    main()
