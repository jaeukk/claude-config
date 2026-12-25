import argparse

import numpy as np

from patterns import load_configuration

p = argparse.ArgumentParser()
p.add_argument("config")
p.add_argument("--kmax", type=float)
p.add_argument("--out")
a = p.parse_args()
r, L = load_configuration(a.config)
m = int(a.kmax * L / 2 / np.pi)
n = np.stack(np.meshgrid(range(-m, m + 1), range(-m, m + 1)), -1).reshape(-1, 2)
q = (n**2).sum(1)
keep = (q > 0) & (2 * np.pi / L * q**0.5 <= a.kmax)
n, q = n[keep], q[keep]
s = abs(np.exp(-2j * np.pi / L * r @ n.T).sum(0)) ** 2 / len(r)
with open(a.out, "w") as f:
    print("k,S,count", file=f)
    for x in np.unique(q):
        print(2 * np.pi / L * x**0.5, s[q == x].mean(), (q == x).sum(), sep=",", file=f)
