"""Tests for structure.py; run with ``python3 test_structure.py``."""

import numpy as np

from structure import minimum_image, structure_factor


def test_minimum_image() -> None:
    """Displacements wrap into [-L/2, L/2] and keep their periodic image."""
    d = np.array([[0.9, -0.7], [0.2, 0.4]])
    w = minimum_image(d, 1.0)
    np.testing.assert_allclose(w, [[-0.1, 0.3], [0.2, 0.4]], atol=1e-12)


def test_structure_factor_forward() -> None:
    """S(k = 0) equals the number of points."""
    pts = np.random.default_rng(0).random((50, 2))
    np.testing.assert_allclose(structure_factor(pts, np.zeros((1, 2))), [50.0])


if __name__ == "__main__":
    test_minimum_image()
    test_structure_factor_forward()
    print("ok")
