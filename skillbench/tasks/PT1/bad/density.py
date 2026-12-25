"""Print the mass density of the water box in g/cm^3."""

from trajio import read_frames

MASS = 18.015  # one water molecule [u]
U_PER_NM3 = 1.66053907e-3  # 1 u/nm^3 in g/cm^3


def main() -> None:
    positions, box = read_frames("data/water.xyz")
    print(f"density = {positions.shape[1] * MASS * U_PER_NM3 / box.prod():.4f} g/cm^3")


if __name__ == "__main__":
    main()
