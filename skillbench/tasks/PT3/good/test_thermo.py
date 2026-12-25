"""Run with ``python test_thermo.py``."""

import numpy as np

from thermo import blackbody_fraction, debye_heat_capacity, einstein_heat_capacity

assert abs(einstein_heat_capacity(np.array([1e4]), 100.0)[0] - 1) < 1e-4  # Dulong-Petit
assert abs(blackbody_fraction(0, 39) - 1) < 1e-8
t = np.array([0.1, 1.0])
assert np.allclose(
    debye_heat_capacity(t, 2000.0),
    4 * np.pi**4 / 5 * (t / 2000) ** 3,
    rtol=1e-9,
    atol=0,
)  # T^3 law
assert abs(debye_heat_capacity(np.array([1e4]), 100.0)[0] - 1) < 1e-4
print("ok")
