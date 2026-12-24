"""Pair statistics of 2D point patterns in a periodic square box."""

import os

import numpy as np


def minimum_image(d, box_length):
    """Wrap displacement vectors into the minimum-image convention.

    Parameters
    ----------
    d : (..., 2) ndarray
        Displacements [box units].
    box_length : float
        Side of the periodic box [box units].

    Returns
    -------
    (..., 2) ndarray
        Wrapped displacements [box units].
    """
    out = d.copy()
    for axis in range(out.shape[-1]):
        out[..., axis] -= box_length * np.round(out[..., axis] / box_length)
    return out


def load_points(path):
    """Load an (N, 2) point pattern saved as text or as .npy.

    Parameters
    ----------
    path : str
        File name; a .npy suffix selects the binary format.

    Returns
    -------
    (N, 2) ndarray
        Positions [box units].
    """
    if os.path.splitext(path)[1] == ".npy":
        return np.load(path)
    return np.loadtxt(path)


def radial_distribution(points, box_length, dr):
    """Radial distribution function g(r) up to half the box side.

    Parameters
    ----------
    points : (N, 2) ndarray
        Positions in the periodic box [box units].
    box_length : float
        Side of the periodic box [box units].
    dr : float
        Bin width [box units].

    Returns
    -------
    r : (n_bins,) ndarray
        Bin centers [box units].
    g : (n_bins,) ndarray
        g(r) in each bin [dimensionless].
    """
    n = len(points)
    d = minimum_image(points[:, None, :] - points[None, :, :], box_length)
    dist = np.sqrt((d**2).sum(-1))[np.triu_indices(n, k=1)]
    edges = np.arange(0.0, box_length / 2 + dr, dr)
    counts, _ = np.histogram(dist, bins=edges)
    rho = n / box_length**2
    shell = np.pi * (edges[1:] ** 2 - edges[:-1] ** 2)
    g = 2 * counts / (n * rho * shell)  # each unordered pair counted once
    return 0.5 * (edges[1:] + edges[:-1]), g


def structure_factor(points, k):
    """Structure factor S(k) = |sum_j exp(-i k.x_j)|^2 / N.

    Parameters
    ----------
    points : (N, 2) ndarray
        Positions [box units].
    k : (M, 2) ndarray
        Wavevectors [1/box units].

    Returns
    -------
    (M,) ndarray
        S(k) [dimensionless].
    """
    phase = np.exp(-1j * points @ k.T)
    return np.abs(phase.sum(0)) ** 2 / len(points)
