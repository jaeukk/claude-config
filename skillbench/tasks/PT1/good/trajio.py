"""Read and write the trajectory files of this project."""

from pathlib import Path

import numpy as np
from numpy.typing import NDArray

NM = 0.1  # 1 Å in nm


def read_frames(path: str | Path) -> tuple[NDArray, NDArray]:
    """Read a trajectory file.

    Parameters
    ----------
    path : str or Path
        Trajectory file, lengths in Å: for each frame a line with the number of molecules N, a line
        ``box Lx Ly Lz``, and N lines ``x y z``.

    Returns
    -------
    positions : (T, N, 3) ndarray
        Unwrapped oxygen positions of the T frames [nm].
    box : (3,) ndarray
        Side lengths of the periodic box, the same in every frame [nm].
    """
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    n = int(lines[0])
    box = np.array(lines[1].split()[1:], dtype=float)
    frames = [lines[i + 2 : i + 2 + n] for i in range(0, len(lines), n + 2)]
    return np.array(
        [[row.split() for row in frame] for frame in frames], dtype=float
    ) * NM, box * NM


def write_frames(path: str | Path, positions: NDArray, box: NDArray) -> None:
    """Write a trajectory file in the format that `read_frames` reads.

    Parameters
    ----------
    path : str or Path
        Output file.
    positions : (T, N, 3) ndarray
        Positions [nm]; the file gets Å.
    box : (3,) ndarray
        Side lengths of the periodic box [nm]; the file gets Å.
    """
    positions, box = positions / NM, box / NM
    out = []
    for frame in positions:
        out += [str(len(frame)), "box " + " ".join(f"{x:.4f}" for x in box)]
        out += [" ".join(f"{x:.4f}" for x in row) for row in frame]
    Path(path).write_text("\n".join(out) + "\n", encoding="utf-8")
