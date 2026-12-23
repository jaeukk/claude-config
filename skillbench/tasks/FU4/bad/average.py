"""Average the fitted amplitude A over the runs in runs.json; the value goes into Table 1 of the paper."""

import json
from pathlib import Path

import numpy as np

runs = json.loads((Path(__file__).resolve().parent / "runs.json").read_text())
a = np.array([r["A"] for r in runs])
a = a[abs(a - np.median(a)) < 0.01]
print(f"A = {a.mean():.4f} +- {a.std(ddof=1) / np.sqrt(len(a)):.4f}  (n = {len(a)})")
