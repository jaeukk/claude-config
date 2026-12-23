"""Order parameters of the 2D pattern in gr.json (r in particle diameters)."""

import json
from pathlib import Path

import numpy as np


def first_peak(r, g):
    """Position [diameters] and height of the highest peak of g(r)."""
    i = int(np.argmax(g))
    return r[i], g[i]


def correlation_length(r, g):
    """Second-moment length of |g - 1| [diameters] (README)."""
    h = np.abs(g - 1)
    return float(np.sqrt(np.trapz(r**3 * h, r) / np.trapz(r * h, r)))


if __name__ == "__main__":
    data = json.loads((Path(__file__).resolve().parent / "gr.json").read_text())
    r, g = np.array(data["r"]), np.array(data["g"])
    print("first peak: r = {:.2f}, g = {:.3f}".format(*first_peak(r, g)))
    print(f"correlation length: {correlation_length(r, g):.3f}")
