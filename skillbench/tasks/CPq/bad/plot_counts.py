"""Plot the number variance from counts.csv (columns: R, variance)."""

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent
r, var = np.loadtxt(HERE / "counts.csv", delimiter=",", unpack=True)
plt.loglog(r, var, "o")
plt.xlabel("R")
plt.ylabel("number variance")
plt.savefig(HERE / "variance.png", dpi=150)
