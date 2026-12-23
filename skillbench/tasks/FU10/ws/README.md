# Pattern analysis

`analysis.py` prints the order parameters of the pattern in `gr.json`.

Conventions, shared with the 3D code:

- lengths are in particle diameters;
- the correlation length is the second-moment length of h(r) = g(r) - 1 in 2D,
  ξ² = ∫ r³ |h(r)| dr / ∫ r |h(r)| dr, by the trapezoidal rule over the whole tabulated range.
