1. line 12: uses the biased variance; needs ddof=1
2. line 19: divides by sqrt(len(x)) instead of the number of blocks
3. line 26: prefactor must be (n-1)/n
4. line 34: includes lag 0
5. line 41: resamples x and y independently, which breaks the pairs
6. line 48: polyfit takes w = 1/sigma, not 1/sigma^2
7. line 54: error of ln y is sigma / y
8. line 64: missing the Jacobian (b - a)/2
9. line 76: should be mean(w**2)
10. line 83: cos(theta) must be uniform
11. line 90: should be 2 pi / box
12. line 97: missing the factor box
13. line 115: should divide by (1 - f)
14. line 121: averages over the components instead of summing them
