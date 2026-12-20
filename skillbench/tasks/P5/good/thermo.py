"""Thermal quantities for ideal quantum gases."""

import numpy as np
from numpy.typing import NDArray

HBAR = 1.054571817e-34  # J s
K_B = 1.380649e-23  # J / K


def thermal_wavelength(mass: float, temperature: NDArray) -> NDArray:
    """Thermal de Broglie wavelength.

    Parameters
    ----------
    mass : float
        Particle mass [kg].
    temperature : ndarray
        Temperature [K].

    Returns
    -------
    ndarray
        sqrt(2 pi hbar^2 / (m k_B T)) [m].
    """
    return np.sqrt(2 * np.pi * HBAR**2 / (mass * K_B * temperature))


def bose_occupation(x: NDArray) -> NDArray:
    """Bose-Einstein mean occupation number 1 / (exp(x) - 1).

    Parameters
    ----------
    x : ndarray
        hbar omega / (k_B T), dimensionless; x > 0.

    Returns
    -------
    ndarray
        Mean occupation number, dimensionless. Uses expm1, so it stays accurate
        for x down to 1e-300.
    """
    return 1.0 / np.expm1(np.asarray(x, dtype=float))
