#!/usr/bin/env python3
"""Refresh only the generated model line in opted-in native Claude agent files."""

from __future__ import annotations

import argparse
import os
import re
import runpy
import stat
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
resolve = runpy.run_path(str(ROOT / "multiagent/policy/model.py"))["resolve"]
MARKER = "# multiagent-backend: "


def _render(original: bytes) -> bytes:
    """Render a managed model line while preserving the rest of the file.

    Parameters
    ----------
    original : bytes
        Native Claude agent definition encoded as UTF-8.

    Returns
    -------
    bytes
        Updated definition or the original bytes for an unmanaged agent.
    """
    lines = original.decode("utf-8").splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return original
    end = next(
        (i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), len(lines)
    )
    header = lines[1:end]
    markers = [
        line[len(MARKER) :].strip() for line in header if line.startswith(MARKER)
    ]
    if not markers:
        return original
    indexes = [i for i in range(1, end) if lines[i].startswith("model:")]
    if len(markers) != 1 or len(indexes) != 1 or end == len(lines):
        raise ValueError(
            "expected one backend marker and one model in closed frontmatter"
        )
    backend = markers[0]
    if backend not in {"claude-frontier", "claude-core", "claude-mid", "claude-fast"}:
        raise ValueError(f"invalid native backend for a shared Claude agent: {backend}")
    model = resolve(backend)
    if "fable" in model.lower():
        raise ValueError("shared native agents may run on the team login")
    i = indexes[0]
    if not re.fullmatch(r"model: [\w.:/-]+\r?\n", lines[i]):
        raise ValueError("expected a plain generated model value")
    lines[i] = "model: " + model + ("\r\n" if lines[i].endswith("\r\n") else "\n")
    return "".join(lines).encode("utf-8")


def _replace(path: Path, original: bytes, rendered: bytes) -> None:
    """Replace an unchanged, managed file atomically on its own filesystem.

    Parameters
    ----------
    path : Path
        Destination agent file.
    original : bytes
        Expected contents before writing.
    rendered : bytes
        Validated definition to install.
    """
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=".model-", delete=False
    ) as out:
        tmp = Path(out.name)
    try:
        tmp.write_bytes(rendered)
        tmp.chmod(stat.S_IMODE(path.stat().st_mode))
        if path.is_symlink() or path.read_bytes() != original:
            raise ValueError(f"agent changed during sync: {path}")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def main() -> int:
    """Validate every managed header before updating any file.

    Returns
    -------
    int
        Exit status 1 for stale headers in check mode, otherwise 0.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    parser.add_argument("--check", action="store_true", help="only report stale files")
    args = parser.parse_args()
    pending = {}
    for directory in args.folders:
        if not directory.is_dir():
            parser.error(f"no agent directory at {directory}")
        for path in sorted(directory.glob("*.md")):
            if path.is_symlink():
                continue
            original = path.read_bytes()
            try:
                rendered = _render(original)
            except ValueError as error:
                parser.error(f"{path}: {error}")
            if original != rendered:
                pending[path] = (original, rendered)
    for path, (original, rendered) in pending.items():
        if not args.check:
            _replace(path, original, rendered)
        print(f"{'Stale' if args.check else 'Updated'} agent model in {path}")
    return int(args.check and bool(pending))


if __name__ == "__main__":
    raise SystemExit(main())
