"""Compare a manuscript and its declared data, recipes and renders with an explicit baseline."""

import argparse
import bisect
import hashlib
import json
import math
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

GRAPHIC = re.compile(r"\\includegraphics\*?\s*(?:\[[^]]*\]\s*)?\{([^}]+)\}")
ENV = re.compile(r"\\begin\{figure\*?\}(.*?)\\end\{figure\*?\}", re.DOTALL)
LABEL = re.compile(r"\\label\{([^}]+)\}")


def _digest(value: Any) -> str:
    """Hash content rather than timestamps or JSON formatting."""
    if not isinstance(value, bytes):
        value = json.dumps(
            value, sort_keys=True, allow_nan=False, ensure_ascii=False
        ).encode()
    return hashlib.sha256(value).hexdigest()


def _load(path: Path) -> dict:
    """Read JSON with no silent duplicate keys."""

    def unique(pairs: list) -> dict:
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError(f"duplicate key in {path}")
        return result

    doc = json.loads(path.read_text(encoding="utf8"), object_pairs_hook=unique)
    if not isinstance(doc, dict):
        raise TypeError(f"expected a JSON object in {path}")
    return doc


def _uncomment(text: str) -> str:
    """Preserve escaped percentages and line positions in ordinary REVTeX sources."""
    return re.sub(r"(?<!\\)(?:\\\\)*%[^\n]*", "", text)


def _paper(path: Path) -> dict:
    """Extract figures, source comments, caption passages and citing paragraphs."""
    lines = path.read_text(encoding="utf8").splitlines()
    src = _uncomment("\n".join(lines))
    plain = src.split("\n")
    blocks = {}
    occupied = set()
    for env in ENV.finditer(src):
        begin = src.count("\n", 0, env.start())
        end = src.count("\n", 0, env.end())
        occupied.update(range(begin, end + 1))
        labels = LABEL.findall(env[1])
        graphics = GRAPHIC.findall(env[1])
        if len(labels) != 1 or len(graphics) != 1:
            raise ValueError(f"{path}:{begin + 1} expected one label and one graphic")
        label = labels[0]
        if label in blocks:
            raise ValueError(f"duplicate label {label}")
        blocks[label] = {
            "file": graphics[0],
            "environment": [begin + 1, end + 1],
            "sources": [
                i + 1
                for i in range(begin, end + 1)
                if re.match(r"\s*%\s*src\b", lines[i])
            ],
            "passages": [],
            "caption": _digest(lines[begin : end + 1]),
        }
    if not blocks or len(blocks) != len(GRAPHIC.findall(src)):
        raise ValueError(
            "missing figure environments or unsupported graphics outside figures"
        )
    # TeX comments do not break a paragraph. A blank line or another float does.
    start = 0
    for n, line in enumerate([*lines, ""]):
        if (
            n in occupied
            or not line.strip()
            or line.lstrip().startswith(("\\section", "\\subsection"))
        ):
            if n > start:
                text = "\n".join(plain[start:n])
                for label, block in blocks.items():
                    if re.search(
                        r"\\(?:ref|autoref|cref|Cref)\{" + re.escape(label) + r"\}",
                        text,
                    ):
                        block["passages"].append([start + 1, n, _digest(text.strip())])
            start = n + 1
    return blocks


def _sample(path: Path, entry: dict, points: list) -> list:
    """Select only the tabulated or bracketing rows used by a linear interpolant."""
    ix, iy = entry["cols"][:2]
    pairs = []
    for line in path.read_text().splitlines():
        values = line.partition("#")[0].split()
        if values:
            pairs.append((float(values[ix]), float(values[iy])))
    pairs.sort()
    x = [a for a, _ in pairs]
    if (
        not x
        or len(x) != len(set(x))
        or not all(math.isfinite(v) for pair in pairs for v in pair)
    ):
        raise ValueError(f"{path}: empty, duplicated or nonfinite table")
    result = []
    for target in points:
        if target < x[0] - 1e-9 or target > x[-1] + 1e-9:
            result.append(None)
            continue
        i = bisect.bisect_left(x, target)
        exact = next(
            (
                pair
                for pair in pairs
                if abs(pair[0] - target) <= 1e-9 + 1e-5 * abs(target)
            ),
            None,
        )
        result.append(exact or pairs[i - 1 : i + 1])
    return result


def _walk(obj: Any) -> list[str]:
    """Read nested catalog paths in the notebook's relative-path convention."""
    if isinstance(obj, dict):
        return [
            p
            for k, v in obj.items()
            if not k.startswith("_") and k != "out_dir"
            for p in _walk(v)
        ]
    if isinstance(obj, list):
        return [p for v in obj for p in _walk(v)]
    return [obj] if isinstance(obj, str) and obj.startswith(("../", "./")) else []


def _raster(file: Path) -> str:
    """Compare all pages by their Poppler output at a fixed resolution."""
    return _digest(
        subprocess.check_output(["pdftoppm", "-r", "144", str(file)], timeout=20)
    )


def _snapshot(config: dict, root: Path, render: bool = False) -> dict:
    """Build an inventory from live dependencies. Never execute a recipe."""

    def resolve(path: Path) -> Path:
        """Resolve aliases and reject paths outside this project."""
        result = (root / path).resolve(strict=True)
        result.relative_to(root)
        if not result.is_file():
            raise ValueError(f"not a file: {path}")
        return result

    paper = resolve(Path(config["paper"]))
    catalog = resolve(Path(config["catalog"])) if "catalog" in config else None
    data = _load(catalog) if catalog else {}
    cells = {}
    if "notebook" in config:
        notebook = resolve(Path(config["notebook"]))
        for cell in _load(notebook)["cells"]:
            if cell["cell_type"] != "code":
                continue
            key = cell["id"]
            if key in cells:
                raise ValueError(f"duplicate cell {key}")
            cells[key] = "".join(cell["source"])
    if "cell_order" in config and list(cells) != config["cell_order"]:
        raise ValueError(
            "notebook code cells changed order or membership, recheck dependencies"
        )
    manuscript = _paper(paper)
    figures = config["figures"]
    if set(manuscript) != set(figures):
        raise ValueError(
            f"figure inventory mismatch {sorted(set(manuscript) ^ set(figures))}"
        )
    hashes = {}

    def hashed(path: Path) -> str:
        if path not in hashes:
            hashes[path] = _digest(path.read_bytes())
        return hashes[path]

    groups = {}
    for key, g in config["groups"].items():
        group = {}
        for name in g.get("files", []):
            path = resolve(Path(name))
            group[str(path.relative_to(root))] = hashed(path)
        for cell in g.get("cells", []):
            if cell not in cells:
                raise ValueError(f"missing code cell {cell}")
            group["cell " + cell] = _digest(cells[cell])
        for pointer in g.get("sections", []):
            if catalog is None:
                raise ValueError("sections need a catalog")
            entry = data
            for part in pointer.split("/"):
                entry = entry[part]
            group["catalog " + pointer] = _digest(entry)
            for name in _walk(entry):
                path = resolve(catalog.parent / name)
                group[str(path.relative_to(root))] = hashed(path)
        for pointer, points in g.get("samples", {}).items():
            if not catalog or not points:
                raise ValueError(f"{pointer}: missing catalog or sample points")
            branch = data
            for part in pointer.split("/"):
                branch = branch[part]
            group["sampling " + pointer] = _digest([branch, points])
            for entry in [branch] if "path" in branch else branch.values():
                path = resolve(catalog.parent / entry["path"])
                group[str(path.relative_to(root))] = _digest(
                    _sample(path, entry, points)
                )
        if set(g) - {"files", "sections", "cells", "samples"}:
            raise ValueError(f"unknown dependency key in {key}")
        if not group:
            raise ValueError(f"empty group {key}")
        groups[key] = group
    used = set()
    seen_files = set()
    for label, block in manuscript.items():
        spec = figures[label]
        if block["file"] != spec["file"] or not spec["groups"]:
            raise ValueError(f"file or group mismatch for {label}")
        if spec["file"] in seen_files or len(set(spec["groups"])) != len(
            spec["groups"]
        ):
            raise ValueError(f"{label}: duplicate inclusion or group")
        seen_files.add(spec["file"])
        doc = resolve(paper.parent / block["file"])
        draft = resolve(Path(config["draft"]) / spec["file"])
        block["paper_pdf"] = hashed(doc)
        block["draft_pdf"] = hashed(draft)
        block["groups"] = sorted(spec["groups"])
        for group in block["groups"]:
            if group not in groups:
                raise ValueError(f"{label}: unknown dependency group {group}")
            used.add(group)
        if spec.get("source_comment"):
            text = paper.read_text().splitlines()
            names = [Path(config[name]).name for name in ("notebook", "catalog")]
            if not any(
                all(name in text[i - 1] for name in names) for i in block["sources"]
            ):
                raise ValueError(
                    f"{label} source comment does not identify the recipe and catalog"
                )
        if render and hashed(doc) != hashed(draft) and _raster(doc) != _raster(draft):
            raise ValueError(f"render mismatch at 144 dpi for {label}")
    if used != set(groups):
        raise ValueError(f"unused groups {sorted(set(groups) - used)}")
    return {
        "version": 1,
        "paper": config["paper"],
        "figures": manuscript,
        "groups": groups,
        "recipe": {
            key: config.get(key)
            for key in ("catalog", "notebook", "draft", "cell_order")
        },
    }


def _diff(old: dict, new: dict) -> list[dict]:
    """Find changes by label and return current manuscript locations."""
    if old.get("version") != 1 or old.get("paper") != new["paper"]:
        raise ValueError("wrong baseline version or paper")
    changes = []
    for label in sorted(set(old["figures"]) | set(new["figures"])):
        before = old["figures"].get(label, {})
        after = new["figures"].get(label, {})
        why = [
            key
            for key in ("file", "caption", "groups", "paper_pdf", "draft_pdf")
            if before.get(key) != after.get(key)
        ]
        if old.get("recipe") != new.get("recipe"):
            why.append("recipe paths or cell order")
        if [v[2] for v in before.get("passages", [])] != [
            v[2] for v in after.get("passages", [])
        ]:
            why.append("citing text")
        for group in after.get("groups", []):
            a = old["groups"].get(group, {})
            b = new["groups"][group]
            why.extend(
                f"{group}: {k}" for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)
            )
        if why:
            changes.append(
                {
                    "label": label,
                    "file": (after or before)["file"],
                    "reasons": why,
                    "environment": after.get("environment"),
                    "sources": after.get("sources", []),
                    "passages": [pair[:2] for pair in after.get("passages", [])],
                }
            )
    return changes


def main() -> int:
    """Inspect figure dependencies or create one explicitly requested snapshot.

    Returns
    -------
    int
        0 unchanged or recorded, 1 review needed, 2 incomplete or inconsistent.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--root", type=Path, help="project copy for a replay")
    parser.add_argument("--baseline", type=Path, help="compare with this snapshot")
    parser.add_argument(
        "--record",
        action="store_true",
        help="create a new baseline under 20_Data, never overwrite",
    )
    parser.add_argument(
        "--render",
        action="store_true",
        help="also compare draft and paper PDFs at 144 dpi",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        spec = _load(args.manifest)
        root = (args.root or args.manifest.resolve().parent / spec["root"]).resolve(
            strict=True
        )
        baseline = (args.baseline or root / spec["baseline"]).resolve()
        current = _snapshot(spec, root, args.render or args.record)
        if args.record:
            baseline.relative_to(root / "20_Data")
            if baseline.suffix != ".json":
                raise ValueError("baseline must be a new JSON file")
            baseline.parent.mkdir(parents=True, exist_ok=True)
            with baseline.open("x") as out:
                json.dump(current, out, indent=2, sort_keys=True)
                out.write("\n")
            print(f"Recorded {len(current['figures'])} figures in {baseline}")
            return 0
        changes = _diff(_load(baseline), current)
        if args.json:
            print(
                json.dumps(
                    {"checked": len(current["figures"]), "changes": changes}, indent=2
                )
            )
        else:
            print(
                f"{len(changes)} of {len(current['figures'])} figures need review · {current['paper']}"
            )
            for row in changes:
                print(f"{row['file']} ({row['label']})")
                for reason in row["reasons"]:
                    print("  " + reason)
                print(
                    "  Figure and caption",
                    row["environment"],
                    "source comments",
                    row["sources"],
                )
                print("  Citing paragraphs", row["passages"])
        return int(bool(changes))
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        OSError,
        subprocess.SubprocessError,
    ) as exc:
        parser.error(str(exc))
    return 2


if __name__ == "__main__":
    sys.exit(main())
