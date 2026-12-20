---
paths:
  - "**/*.py"
  - "**/*.ipynb"
---
# Python core rules (full standards: the python-guidelines skill)
- Public functions: type hints and a NumPy-style docstring whose Parameters and Returns state units.
- Randomness: `rng = np.random.default_rng(seed)` with the seed as a parameter; never `np.random.seed`.
- Paths: `pathlib.Path`; no `sys.path` edits; shared modules through `pip install -e`.
- Floats: no `==` between computed floats; `np.isclose` with stated tolerances.
- Vectorize over particles; never grow an array inside a loop.
- After editing: `uvx ruff format <files>`, then `uvx ruff check <files>`.
- An existing file's own style wins over these rules.
