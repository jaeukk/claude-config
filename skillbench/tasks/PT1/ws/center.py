"""Write centered.xyz: the trajectory with the center of mass of every frame at the origin."""

from trajio import read_frames, write_frames


def main() -> None:
    positions, box = read_frames("data/water.xyz")
    write_frames("centered.xyz", positions - positions.mean(1, keepdims=True), box)


if __name__ == "__main__":
    main()
