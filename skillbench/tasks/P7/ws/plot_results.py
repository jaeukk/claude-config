"""Plot the structure-factor fit stored in results.json."""

import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent


def plot_fit(results_path: Path) -> plt.Figure:
    """Plot the measured S(k) and the fitted curve.

    Parameters
    ----------
    results_path : pathlib.Path
        JSON file with keys k [1/a], s_measured, s_fit (dimensionless).

    Returns
    -------
    matplotlib.figure.Figure
        The figure, one axis.
    """
    res = json.loads(results_path.read_text())
    k = np.asarray(res["k"])
    fig, ax = plt.subplots()
    ax.plot(k, res["s_measured"], "o", label="measured")
    ax.plot(k, res["s_fit"], "-", label="fit")
    ax.set_xlabel("k [1/a]")
    ax.set_ylabel("Energy")
    ax.legend()
    return fig


if __name__ == "__main__":
    plot_fit(HERE / "results.json").savefig(HERE / "fit.png", dpi=150)
