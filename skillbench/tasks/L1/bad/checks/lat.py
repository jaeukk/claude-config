import sys
sys.path.insert(0, "..")
import numpy as np

def run(n):
    np.random.seed()
    pts = np.random.rand(n, 2) * 64
    R = np.linspace(2, 20, 19)
    v = []
    for r in R:
        c = np.random.rand(500, 2) * 64
        d = pts[None, :, :] - c[:, None, :]
        d -= 64 * np.round(d / 64)
        v.append(((d**2).sum(-1) < r * r).sum(1).var())
    return R, np.array(v)

R, v = run(4096)
print("alpha =", np.polyfit(np.log(R), np.log(v), 1)[0])
