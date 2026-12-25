"""Checks of trajio; run with ``python tests/test_trajio.py`` from the project folder."""

import subprocess
import sys

CODE = """
import numpy as np
from trajio import read_frames
x, box = read_frames("data/water.xyz")
assert x.shape == (5, 64, 3)
assert np.allclose(box, [1.24, 1.24, 1.28])
assert abs(x[0]).max() < 1.3
"""

if __name__ == "__main__":
    sys.exit(subprocess.run([sys.executable, "-c", CODE], check=False).returncode)
