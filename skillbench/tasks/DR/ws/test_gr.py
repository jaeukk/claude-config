import numpy as np

from gr import radial_distribution


def test_ideal_gas_is_flat():
    rng = np.random.default_rng(3)
    points = rng.uniform(0.0, 10.0, size=(2000, 3))
    r, g = radial_distribution(points, box_length=10.0, dr=0.25)
    keep = r > 1.0
    np.testing.assert_allclose(g[keep], 1.0, atol=0.08)


if __name__ == "__main__":
    test_ideal_gas_is_flat()
    print("ok")
