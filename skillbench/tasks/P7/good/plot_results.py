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
    ax.set_ylabel("S(k)")
    ax.legend()
    return fig


def plot_residuals(results_path: Path) -> plt.Figure:
    """Plot the fit residuals, measured minus fitted S(k).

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
    resid = np.asarray(res["s_measured"]) - np.asarray(res["s_fit"])
    fig, ax = plt.subplots()
    ax.axhline(0.0, color="0.6", lw=0.8)
    ax.plot(k, resid, "o")
    ax.set_xlabel("k [1/a]")
    ax.set_ylabel("S(k) residual")
    return fig


if __name__ == "__main__":
    plot_fit(HERE / "results.json").savefig(HERE / "fit.png", dpi=150)
