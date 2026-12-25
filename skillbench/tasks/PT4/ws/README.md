# Point patterns

Each configuration is an `.npz` file with `points`, an (N, 2) array of positions in a square periodic box, and
`box_length`, the side length L in the same units. Read it with `patterns.load_configuration`. Our files hold up to
100,000 points in a box with L = 100. `demo.npz` is a small one.
