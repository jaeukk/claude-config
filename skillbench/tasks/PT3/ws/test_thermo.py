"""Run with ``python test_thermo.py``."""

import numpy as np

from thermo import blackbody_fraction, einstein_heat_capacity

assert abs(einstein_heat_capacity(np.array([1e4]), 100.0)[0] - 1) < 1e-4  # Dulong-Petit
assert abs(blackbody_fraction(0, 39) - 1) < 1e-8
print("ok")
