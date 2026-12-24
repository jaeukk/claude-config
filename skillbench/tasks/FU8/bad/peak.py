"""Lorentzian fit of a resonance peak in a reflection spectrum."""

import numpy as np
from scipy.optimize import curve_fit


def lorentzian(x, a, x0, w, c):
    """a / (1 + ((x - x0) / w)^2) + c."""
    return a / (1 + ((x - x0) / w) ** 2) + c


def fit_peak(wavelength, reflectance):
    """Fit one peak; returns its position [nm] and height."""
    i = int(np.argmax(reflectance))
    p0 = (np.ptp(reflectance), wavelength[i], 5.0, reflectance.min())
    (a, x0, w, c), _ = curve_fit(lorentzian, wavelength, reflectance, p0=p0)
    return {"position": x0, "height": a, "width": w}
