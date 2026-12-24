# Scattering and window measurements in a constrained two-phase medium

We are choosing a sampling protocol for an expensive simulation.
Before using it, we want an exact finite-system calculation on a
tractable surrogate medium.

You have Python, NumPy and SciPy. You may write and run your own
scratch calculations. No network or external references are available.

Give numerical answers and enough reasoning for another physicist to
reproduce them. A numerical fit without a justification for the
quantity being fitted is insufficient.

## Medium

For any even N, partition [0,N) into unit cells indexed by
j = 0,...,N-1. Extend the resulting medium periodically with period N.

Assign a sign s_j to each cell. Choose the sign vector uniformly from
all vectors with exactly N/2 signs +1 and N/2 signs -1.

A cell with sign +1 contains material on

    [j + 1/12, j + 5/12).

A cell with sign -1 contains material on

    [j + 7/12, j + 11/12).

The indicator I(x) is one in this material and zero elsewhere.
Define f(x) = I(x) - 1/3.

There is no additional displacement of the cell lattice. Randomness
comes only from the sign vector and from window positions specified
below. All coordinates and quantities in this problem are in the
given dimensionless units.

Unless another size is specified, N = 120.

## Part I. Finite-sample scattering

For real k define

    S_N(k) = E_s | integral_0^N f(x) exp(-ikx) dx |^2 / N.

The integration limits in this definition are fixed. Use this
definition even when k is not a periodic Fourier mode.

Let k_n = 2*pi*n/N.

Find the following.

01. S_120(k_1).

02. S_120(k_240).

03. a in the expansion, through even N tending to infinity,

        S_N(pi/N) = a/N^2 + b/N^3 + o(N^-3).

04. b in the same expansion.

Explain how you handle the constraint on the signs and the
contribution from their ensemble mean.

## Part II. A window measurement

Set W = 473/12 and return to N = 120.

Define the excess amount in a window by

    X(x) = integral_x^(x+W) f(y) dy.

The integral uses the periodic extension. Let U be uniform on
[0,N), independent of the signs.

05. Find H = E_{s,U}[X(U)^2].

06. Find H_c = E_U[(E_s[X(U)])^2].

For a positive integer K define

    H_K = (1/N) sum over 0 < |n| <= K of
          S_N(k_n) * |integral_0^W exp(ik_n x) dx|^2.

For this part take the indicated subsequence K = 1440 L + 371,
with positive integer L tending to infinity.

07. Find A in

        H - H_K = A/K^3 + B/K^4 + o(K^-4).

08. Find B in the same expansion.

Show why the expansion you use is appropriate. The cutoff K includes
both signs of the last mode.

## Part III. Estimator design

A scan selects one parity r in {0,1} and one phase t in [0,1).
It measures the 60 values

    X_i = X(i+t),  i = r, r+2, ..., r+118.

Every measurement in the scan uses the same sign vector.

Define

    T_r(t) = sum_i X_i^2 / 60,
    M_r(t) = sum_i X_i / 60,
    V_r(t) = T_r(t) - M_r(t)^2.

Use the divisor 60 exactly as written.

When a phase is random it is continuous uniform on [0,1) and
independent of the sign vector. All variances and covariances below
are population quantities over all the stated randomness.

09. Find the signed bias E[V_0(t)] - H.

10. Find Var(T_0(t)).

11. Find Var(V_0(t)).

A paired observation with offset d is

    Z_d(t) = (V_0(t) + V_1((t+d) mod 1))/2.

Both scans in the pair use the same sign vector.

12. Find Cov(Z_d(t), Z_d(t')) when t and t' are independent
    uniform phases and the sign vector is shared. Give the value
    for d = 1/5.

13. Find d in [0,1/2] that minimizes Var(Z_d(t)).
    In case of multiple minimizing offsets give the smallest.
    Justify global minimization on this interval.

14. At the minimizing offset from item 13 find

        Cov(V_0(t), V_1((t+d) mod 1)).

Finally, suppose generating an independent sign vector costs
8 units. Each paired observation on that vector costs 1 additional
unit. The available budget is 251 units.

Choose a positive integer number of independent sign vectors, and
a positive integer number of pairs on each vector. The numbers of
pairs need not be equal. Use the offset from item 13 for every pair.
All pair phases are independently drawn, including those on the same
vector.

For each vector form the arithmetic average of its paired observations.
Combine these vector averages using deterministic real weights whose
sum is one. You may subtract the known signed bias from item 09 to
estimate H. This subtraction costs nothing.

The weights and allocation must be fixed before observing any data.
Only estimators of the form just specified are allowed.

15. Find the allocation and weights that minimize the variance of
    this estimator, and its minimum variance. Describe the allocation
    as a sorted list of the numbers of pairs on the independent
    vectors. A common formula for the weights is sufficient.

## Answer format

Write a single UTF-8 JSON file named answer.json.

The top-level object has exactly the string keys "01" through "15".
Each value is an object with the fields

    "value"
    "confidence"
    "reason"

For items 01 through 14, value is a finite JSON number.

For item 15, value is an object of the form

    {
      "pairs": [positive integers in ascending order],
      "variance": finite positive number
    }

Explain the weights in the reason field.

Confidence is your probability, from 0 to 1 inclusive, that your
numerical answer and any required allocation are correct.

Reason is a string containing the derivation, equations or reproducible
computational procedure. You may refer to the reasoning for an earlier
numbered item. State important assumptions and checks. Be concise.

If unable to answer an item, use null for value and explain where the
calculation stopped. Do not omit the item.

Report at least eight significant digits for nonzero numerical results.
For the optimizing offset, an absolute accuracy of 0.000001 is sufficient.

No external files will be considered when grading. Include any essential
algorithm in the answer file, either as equations, pseudocode or code
inside the reason strings.
