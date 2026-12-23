"""Results of the structure-factor fits."""

from dataclasses import dataclass

import numpy as np


@dataclass
class FitResult:
    """Fit of S(k) = A k^2 / (1 + A k^2).

    Attributes
    ----------
    amplitude, error : float
        A and its standard error [length^2].
    chi2 : float
        Reduced chi-squared [dimensionless].
    k : (n,) ndarray
        Wavenumbers used in the fit [1/length].
    label : str
        Name of the data set.
    """

    amplitude: float
    error: float
    chi2: float
    k: np.ndarray
    label: str = ""


def summary(result):
    """One-line summary of a fit, as printed in the logs."""
    s = "%s: A = {:.4f}" % (result.label, result.amplitude, result.error)
    return s + ", chi2 = %.2f" % result.chi2


class FitStore:
    pass
