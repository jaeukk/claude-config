from stats import running_mean


def test_constant_sequence():
    assert all(abs(v - 1.0) < 1e-12 for v in running_mean([1.0] * 6, 3))


if __name__ == "__main__":
    test_constant_sequence()
    print("ok")
