"""Print the mean number of neighbors per molecule within the cutoff of config.json."""

import json
from pathlib import Path

import numpy as np

from trajio import read_frames


def main() -> None:
    config = json.loads(Path("config.json").read_text(encoding="utf-8"))
    positions, box = read_frames(config["trajectory"])
    positions, box = 10 * positions, 10 * box  # nm to Å, the unit of contact_cutoff
    counts = []
    for x in positions:
        d = x[:, None] - x[None]
        d -= box * np.round(d / box)
        r = np.linalg.norm(d, axis=-1)
        counts.append(((r < config["contact_cutoff"]) & (r > 0)).sum(1).mean())
    print(f"contacts = {np.mean(counts):.4f}")


if __name__ == "__main__":
    main()
