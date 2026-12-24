"""Plot the pressure against the packing fraction of the MD runs."""

import json
from pathlib import Path

import matplotlib.pyplot as plt

runs = [json.loads(p.read_text()) for p in sorted(Path(__file__).resolve().parent.glob("results/md_*.json"))]
plt.plot([d["phi"] for d in runs], [d["pressure"] for d in runs], "o")
plt.xlabel("packing fraction")
plt.ylabel("pressure")
plt.savefig("pressure.png")
