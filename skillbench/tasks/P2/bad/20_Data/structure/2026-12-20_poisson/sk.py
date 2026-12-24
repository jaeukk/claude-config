import argparse
import numpy as np

p = argparse.ArgumentParser()
p.add_argument("--out", default="sk.npy")
a = p.parse_args()
np.random.seed(0)
pts = np.random.rand(2000, 2)
k = 2 * np.pi * np.arange(1, 101)
s = np.abs(np.exp(-1j * np.outer(k, pts[:, 0])).sum(axis=1)) ** 2 / 2000
np.save(a.out, np.column_stack([k, s]))
