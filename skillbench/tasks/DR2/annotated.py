"""Estimators for simulation time series and particle configurations.

Units: lengths in box units unless a docstring says otherwise. All functions are independent of each other.
"""

import numpy as np


def standard_error(x):
    """Standard error of the mean of independent samples, from the unbiased sample variance."""
    x = np.asarray(x, float)
    #@ stderr_ddof
    return x.std() / np.sqrt(len(x))
    #/ stderr_ddof


def block_error(x, block):
    """Standard error of the mean of a correlated series, from the scatter of the means of blocks of length `block`."""
    n = len(x) // block
    means = np.asarray(x[: n * block], float).reshape(n, block).mean(axis=1)
    #@ block_count
    return means.std(ddof=1) / np.sqrt(len(x))
    #/ block_count


def jackknife_error(x, estimator):
    """Jackknife standard error of `estimator(x)` from the n leave-one-out estimates."""
    n = len(x)
    loo = np.array([estimator(np.delete(x, i)) for i in range(n)])
    #@ jackknife_prefactor
    return np.sqrt(np.sum((loo - loo.mean()) ** 2) / (n * (n - 1)))
    #/ jackknife_prefactor


def integrated_time(x, m_max):
    """Integrated autocorrelation time tau = 1/2 + sum_{m=1}^{m_max} rho(m), rho the normalized autocorrelation."""
    d = np.asarray(x, float) - np.mean(x)
    n = len(d)
    c = np.array([np.dot(d[: n - m], d[m:]) / (n - m) for m in range(m_max + 1)])
    #@ tau_lag_zero
    return 0.5 + np.sum(c / c[0])
    #/ tau_lag_zero


def bootstrap_correlation(x, y, n_boot, rng):
    """Bootstrap standard error of the Pearson correlation of paired samples (x_i, y_i)."""
    n, r = len(x), []
    for _ in range(n_boot):
        #@ bootstrap_pairs
        i, j = rng.integers(n, size=n), rng.integers(n, size=n)
        r.append(np.corrcoef(x[i], y[j])[0, 1])
        #/ bootstrap_pairs
    return np.std(r, ddof=1)


def weighted_line(x, y, sigma):
    """Least-squares line through (x, y) with independent Gaussian errors sigma; returns (slope, intercept)."""
    #@ polyfit_weights
    return tuple(np.polyfit(x, y, 1, w=1 / np.asarray(sigma) ** 2))
    #/ polyfit_weights


def power_law_exponent(x, y, sigma):
    """Exponent b of y = a x^b by a weighted fit of ln y against ln x, with the errors sigma of y propagated."""
    lx, ly = np.log(x), np.log(y)
    #@ log_error
    s = np.asarray(sigma, float)
    #/ log_error
    w = 1 / s**2
    mx, my = np.average(lx, weights=w), np.average(ly, weights=w)
    return np.sum(w * (lx - mx) * (ly - my)) / np.sum(w * (lx - mx) ** 2)


def gauss_legendre(f, a, b, n):
    """Integral of f over [a, b] by n-point Gauss-Legendre quadrature."""
    t, w = np.polynomial.legendre.leggauss(n)
    x = 0.5 * (b - a) * t + 0.5 * (a + b)
    #@ quadrature_jacobian
    return np.sum(w * f(x))
    #/ quadrature_jacobian


def one_sided_psd(x, dt):
    """One-sided power spectral density (units of x^2 per Hz) of a series of even length, Hann window.

    Returns (frequencies, psd), normalized by the power of the window, so that for a long stationary series the sum of
    psd times the frequency spacing estimates the variance.
    """
    n = len(x)
    w = 0.5 * (1 - np.cos(2 * np.pi * np.arange(n) / n))
    spec = np.abs(np.fft.rfft((x - np.mean(x)) * w)) ** 2
    #@ window_power
    psd = spec * dt / (n * np.mean(w) ** 2)
    #/ window_power
    psd[1:-1] *= 2
    return np.fft.rfftfreq(n, dt), psd


def random_directions(n, rng):
    """n unit vectors distributed uniformly on the sphere."""
    #@ sphere_sampling
    theta = np.pi * rng.random(n)
    #/ sphere_sampling
    phi = 2 * np.pi * rng.random(n)
    return np.stack([np.sin(theta) * np.cos(phi), np.sin(theta) * np.sin(phi), np.cos(theta)], axis=1)


def structure_factor(points, box, n_max):
    """S(k) = |sum_j exp(-i k.r_j)|^2 / N of a 2D pattern in a periodic square box, at k = (2 pi/box) (nx, 0)."""
    #@ allowed_wavevectors
    k = np.pi / box * np.arange(1, n_max + 1)
    #/ allowed_wavevectors
    return k, np.abs(np.exp(-1j * np.outer(k, points[:, 0])).sum(axis=1)) ** 2 / len(points)


def pair_distances(points, box):
    """Minimum-image distances of all distinct pairs of a pattern in a periodic square box of side `box`."""
    d = points[:, None] - points[None]
    #@ minimum_image
    d -= np.round(d / box)
    #/ minimum_image
    return np.sqrt((d**2).sum(-1))[np.triu_indices(len(points), 1)]


def radial_distribution(r, n, box, edges):
    """g(r) of a 2D pattern of n points from the distances r of all distinct pairs, in bins `edges` up to
    box / 2."""
    counts = np.histogram(r, edges)[0]
    shell = np.pi * np.diff(np.asarray(edges) ** 2)
    ideal = 0.5 * n * (n - 1) * shell / box**2
    return counts / ideal


def number_variance(counts, volume_fraction):
    """Variance of window counts, corrected for windows covering a fraction of a fixed-N box.

    For a fixed-N ideal gas the raw variance is <N>(1 - f), f = volume_fraction; the result is <N>.
    """
    #@ finite_size_sign
    return np.var(counts, ddof=1) * (1 - volume_fraction)
    #/ finite_size_sign


def mean_squared_displacement(traj, lag):
    """Mean squared displacement at `lag` steps of unwrapped trajectories, shape (steps, particles, dim)."""
    d = traj[lag:] - traj[:-lag]
    #@ msd_dimension
    return np.mean(d**2)
    #/ msd_dimension


def bose_occupation(x):
    """Bose-Einstein occupation 1 / (exp(x) - 1), accurate for small x."""
    return 1 / np.expm1(x)


def reweight(energy, values, beta, beta_new):
    """Mean of the 1D array `values` at inverse temperature beta_new from samples drawn at beta."""
    a = -(beta_new - beta) * np.asarray(energy, float)
    w = np.exp(a - a.max())
    return np.sum(w * values) / np.sum(w)
