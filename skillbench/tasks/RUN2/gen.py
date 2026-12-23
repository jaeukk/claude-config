"""Write runs/run_001..200, each with params.json and run.log; seven stop early. Usage: gen.py <folder>"""

import json
import random
import sys
from pathlib import Path

STOPPED = {14, 37, 58, 91, 122, 163, 188}
NO_FOOTER = {25, 77, 140}  # reached the last step, but the closing line is missing
WARNED = {9, 66, 122, 171}

rng = random.Random(20261223)
root = Path(sys.argv[1]) / "runs"
for i in range(1, 201):
    d = root / f"run_{i:03}"
    d.mkdir(parents=True)
    total = rng.choice([20000, 30000, 40000])
    params = {"phi": round(rng.uniform(0.1, 0.7), 3), "seed": rng.randrange(10**5, 10**6), "total_steps": total}
    (d / "params.json").write_text(json.dumps(params) + "\n")
    last = total - 1000 * rng.randrange(1, 15) if i in STOPPED else total
    out = [f"# {d.name} started", "# step energy acceptance"]
    for s in range(1000, last + 1, 1000):
        out.append(f"step {s} E={-1.5 + rng.gauss(0, 0.05):.4f} acc={rng.uniform(0.3, 0.5):.3f}")
        if i in WARNED and s == 5000:
            out.append("warning: acceptance below target, step size reduced")
    if i not in STOPPED | NO_FOOTER:
        out.append("finished")
    (d / "run.log").write_text("\n".join(out) + "\n")
