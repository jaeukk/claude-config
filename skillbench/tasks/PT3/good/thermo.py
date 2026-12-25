"""Reduced thermal functions of solids and radiation."""

from collections.abc import Callable

import numpy as np
from numpy.typing import NDArray


def quad_gl(f: Callable[[NDArray], NDArray], a: float, b: float, n: int = 64) -> float:
    """Integral of f from a to b by Gauss-Legendre quadrature with n nodes.

    Parameters
    ----------
    f : callable
        Vectorized integrand.
    a, b : float
        Limits [units of the integration variable].
    n : int
        Number of nodes.

    Returns
    -------
    float
        The integral [units of f times units of the integration variable].
    """
    x, w = np.polynomial.legendre.leggauss(n)
    return float((b - a) / 2 * np.sum(w * f((b - a) / 2 * x + (a + b) / 2)))


def einstein_heat_capacity(temperature: NDArray, theta_e: float) -> NDArray:
    """Einstein heat capacity per atom, in units of 3 k_B.

    Parameters
    ----------
    temperature : ndarray
        Temperature T [K], T > 0.
    theta_e : float
        Einstein temperature [K].

    Returns
    -------
    ndarray
        C / (3 k_B) [dimensionless]; 1 at high temperature.
    """
    y = theta_e / (2 * np.asarray(temperature, dtype=float))
    return (2 * y * np.exp(-y) / -np.expm1(-2 * y)) ** 2


def blackbody_fraction(x1: float, x2: float) -> float:
    """Fraction of black-body radiation between two reduced frequencies.

    Parameters
    ----------
    x1, x2 : float
        Reduced frequencies h nu / (k_B T) [dimensionless], 0 <= x1 < x2 < 40.

    Returns
    -------
    float
        Radiated power between x1 and x2 over the total [dimensionless].
    """
    return 15 / np.pi**4 * quad_gl(lambda x: x**3 / np.expm1(x), x1, x2)


def debye_heat_capacity(temperature: NDArray, theta_d: float) -> NDArray:
    """Debye heat capacity per atom, in units of 3 k_B.

    Parameters
    ----------
    temperature : ndarray
        Temperature T [K], T > 0.
    theta_d : float
        Debye temperature [K].

    Returns
    -------
    ndarray
        C / (3 k_B) [dimensionless]; 1 at high temperature, (4 pi^4 / 5) (T / theta_d)^3 at low temperature.
    """

    def debye(top: float) -> float:
        # The integrand is below 1e-16 of the integral beyond x = 60: a longer interval only spreads the nodes.
        return (
            3
            / top**3
            * quad_gl(
                lambda x: x**4 * np.exp(-x) / np.expm1(-x) ** 2, 0, min(top, 60.0)
            )
        )

    return np.vectorize(debye, otypes=[float])(
        theta_d / np.asarray(temperature, dtype=float)
    )
