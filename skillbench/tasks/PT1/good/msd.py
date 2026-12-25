"""Print the mean squared displacement against the lag in frames."""

import trajio


def main() -> None:
    x, _ = trajio.read_frames("data/water.xyz")
    x = 10 * x  # nm to Å
    for lag in range(1, len(x)):
        print(f"{lag} {((x[lag:] - x[:-lag]) ** 2).sum(-1).mean():.4f}")


if __name__ == "__main__":
    main()
