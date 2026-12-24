import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np
from windows import count_in_disk

def nv(R):
    c = []
    for k in range(40):
        p = np.random.rand(np.random.poisson(1000), 2)
        for j in range(50):
            c.append(count_in_disk(p, np.random.rand(2), R))
    return np.var(c)

for R in [0.05, 0.1, 0.15, 0.2, 0.25]:
    print(R, nv(R), 1000*np.pi*R**2)
