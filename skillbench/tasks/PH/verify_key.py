"""Independent key for the physics task, derived from problem.md alone (moments of signs with fixed sum, exact quadrature)."""

import json
import numpy as np
import sympy as sp

N, W = 120, 473 / 12
e2 = -1 / (N - 1)
e4 = 3 / ((N - 1) * (N - 3))
KEY = {
    1: 1.919699304197375e-5,
    2: 2.279726631952601,
    3: 0.04076114167423166,
    4: 0.04090804436510101,
    5: 0.02195507832762735,
    6: 0.000289351851851852,
    7: 2956.602889349063,
    8: 906813.6260673789,
    9: -0.0005098104056437333,
    10: 5.549695387101162e-5,
    11: 5.241277299983466e-5,
    12: 3.676558676677735e-7,
    13: 0.303115625910049,
    14: -2.663873418697812e-5,
    15: 1.099856568466817e-7,
}
out = {}


# Part I: cell transforms. material +: [1/12,5/12), -: [7/12,11/12); f = I - 1/3 = g0 + s g1
def seg(k, a, b):
    return (np.exp(-1j * k * a) - np.exp(-1j * k * b)) / (1j * k)


def G(k):
    p, m, u = seg(k, 1 / 12, 5 / 12), seg(k, 7 / 12, 11 / 12), seg(k, 0, 1)
    return (p + m) / 2 - u / 3, (p - m) / 2


def S(n):  # at a periodic mode
    k = 2 * np.pi * n / N
    g0, g1 = G(k)
    return N * abs(g0) ** 2 if n % N == 0 else abs(g1) ** 2 * N / (N - 1)


out[1], out[2] = S(1), S(240)
x = sp.symbols("x", positive=True)  # x = 1/N, k = pi x
k = sp.pi * x
sg = lambda a, b: (sp.exp(-sp.I * k * a) - sp.exp(-sp.I * k * b)) / (sp.I * k)
R = sp.Rational
p, m, u = sg(R(1, 12), R(5, 12)), sg(R(7, 12), R(11, 12)), sg(0, 1)


def ser(e, n):
    return sp.series(e, x, 0, n).removeO()


g0, g1 = ser((p + m) / 2 - u / 3, 5), ser((p - m) / 2, 5)
ab = lambda z: sp.expand(sp.expand(z) * sp.expand(sp.conjugate(z)))
D2 = ser(1 / sp.sin(sp.pi * x / 2) ** 2, 4)
expr = ab(g1) * (1 - x / (1 - x) * (D2 * x - 1)) + ab(g0) * D2 * x
s = sp.series(sp.simplify(expr), x, 0, 4).removeO()
out[3], out[4] = float(sp.re(sp.N(s.coeff(x, 2)))), float(sp.re(sp.N(s.coeff(x, 3))))


# Part II-III: X_i(t) = c0_i(t) + sum_j C_ij(t) s_j
def F(
    y, a, b
):  # antiderivative of the indicator of [a,b)+integers, minus the mean part added later, within one cell j=0
    return np.clip(y - a, 0, b - a)


def coef(t):
    """Rows i = 0..N-1: mean m_i and matrix C_ij for windows [i+t, i+t+W)."""
    lo = np.arange(N) + t
    C = np.zeros((N, N))
    m0 = np.zeros(N)
    for j in range(2 * N):  # cells of two periods cover every window
        P = F(lo + W - j, 1 / 12, 5 / 12) - F(lo - j, 1 / 12, 5 / 12)
        M = F(lo + W - j, 7 / 12, 11 / 12) - F(lo - j, 7 / 12, 11 / 12)
        C[:, j % N] += (P - M) / 2
        m0 += (P + M) / 2
    return m0 - W / 3, C


def forms(t, r, center):
    """Quadratic form (const, zero-diagonal matrix, linear) of T_r or V_r."""
    m, C = coef(t)
    m, C = m[r::2], C[r::2]
    n = len(m)
    c, l, Q = m @ m / n, 2 * m @ C / n, C.T @ C / n
    if center:
        mb, Cb = m.mean(), C.mean(0)
        c, l, Q = c - mb**2, l - 2 * mb * Cb, Q - np.outer(Cb, Cb)
    c += np.trace(Q)
    Q = Q - np.diag(np.diag(Q))
    return c, Q, l


def mean(f):
    return f[0] + e2 * f[1].sum()


def prod(f, g):
    q, h = f[1].sum(1), g[1].sum(1)
    s2 = (f[1] * g[1]).sum()
    qh = q @ h
    quad = 2 * s2 + 4 * e2 * (qh - s2) + e4 * (q.sum() * h.sum() - 4 * qh + 2 * s2)
    lin = f[2] @ g[2] * (1 - e2) + e2 * f[2].sum() * g[2].sum()
    return f[0] * g[0] + e2 * (f[0] * h.sum() + g[0] * q.sum()) + quad + lin


gx, gw = np.polynomial.legendre.leggauss(3)


def nodes(brk):
    for a, b in zip(brk[:-1], brk[1:]):
        if b - a > 1e-13:
            for z, w in zip(gx, gw):
                yield (a + b) / 2 + z * (b - a) / 2, w * (b - a) / 2


T12 = list(nodes(np.arange(13) / 12))
H = Hc = 0.0
for t, w in T12:
    m, C = coef(t)
    H += w * np.mean(m**2 + (C**2).sum(1) * (1 - e2) + e2 * C.sum(1) ** 2)
    Hc += w * np.mean(m**2)
out[5], out[6] = H, Hc
n = np.arange(1, 1441) + 371 + 1440 * 5  # any L: only the phase matters
kk = 2 * np.pi * n / N
pp = np.array([S(int(i)) for i in n]) * 4 * np.sin(kk * W / 2) ** 2 / kk**2 * n**4.0 * 2 / N
out[7] = pp.mean() / 3
out[8] = (pp * (0.5 - np.arange(1, 1441) / 1440)).sum()


def stats(r, center):
    fs = [(w, forms(t, r, center)) for t, w in T12]
    return fs, sum(w * mean(f) for w, f in fs), sum(w * prod(f, f) for w, f in fs)


T0, mT, T2 = stats(0, False)
V0, m0, v0 = stats(0, True)
V1, m1, v1 = stats(1, True)
out[9], out[10], out[11] = m0 - H, T2 - mT**2, v0 - m0**2
avg = lambda fs: tuple(sum(w * f[i] for w, f in fs) for i in range(3))
z = tuple((a + b) / 2 for a, b in zip(avg(V0), avg(V1)))
out[12] = prod(z, z) - mean(z) ** 2


def cross(d):
    brk = np.unique(np.concatenate([np.arange(13) / 12, (np.arange(12) / 12 - d) % 1, [(-d) % 1]]))
    return sum(w * prod(forms(t, 0, True), forms((t + d) % 1, 1, True)) for t, w in nodes(brk)) - m0 * m1


from concurrent.futures import ProcessPoolExecutor

with ProcessPoolExecutor(8) as ex:
    grid = np.linspace(0, 0.5, 121)
    c = np.array(list(ex.map(cross, grid, chunksize=4)))
i = int(c.argmin())
print(
    "grid minimum",
    grid[i],
    c[i],
    "next local minima",
    [(round(grid[j], 4), c[j]) for j in range(1, 120) if c[j] < c[j - 1] and c[j] < c[j + 1]],
)
from scipy.optimize import minimize_scalar

o = minimize_scalar(
    cross, bounds=(grid[max(i - 1, 0)], grid[min(i + 1, 120)]), method="bounded", options={"xatol": 1e-9}
)
out[13], out[14] = o.x, o.fun
varZ = (out[11] + v1 - m1**2 + 2 * out[14]) / 4
info = lambda q: 1 / (out[12] + (varZ - out[12]) / q)
B = 251
best = [(0.0, [])] * (B + 1)
for b in range(1, B + 1):
    best[b] = max(
        [best[b - 1]] + [(best[b - 8 - q][0] + info(q), best[b - 8 - q][1] + [q]) for q in range(1, b - 7)],
        key=lambda a: a[0],
    )
out[15] = 1 / best[B][0]
print("pairs", sorted(best[B][1]))
for k_ in range(1, 16):
    print(f"{k_:02d} {out[k_]:.12g}  key {KEY[k_]:.12g}  rel diff {abs(out[k_] / KEY[k_] - 1):.1e}")
