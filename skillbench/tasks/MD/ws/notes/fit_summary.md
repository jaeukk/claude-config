# Structure-factor fit of the annealed patterns

The small-wavenumber structure factor of the annealed two-dimensional patterns was fitted with
$$S(k) = \frac{A k^2}{1 + A k^2}$$
by least squares over $0.2 \le k a \le 3$, where $a$ is the mean nearest-neighbor distance.

| Patterns | N per pattern | A | Error of A | Reduced chi-squared |
|---|---|---|---|---|
| 1 | 4096 | 0.1203 | 0.0021 | 1.08 |
| 16 | 4096 | 0.1197 | 0.0009 | 0.97 |

Both fits agree within their error bars, and the quadratic scaling $S(k) \approx A k^2$ at small $k$
is the signature of hyperuniformity.

Caveat: the 16-pattern error bar assumes the patterns are independent; this is not yet confirmed.
