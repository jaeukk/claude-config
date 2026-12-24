#!/usr/bin/env python3
"""PostToolUse(Write|Edit|MultiEdit|Bash) hook: report Python-standard violations in the code an edit wrote.

Reads the hook JSON on stdin. For a ``.py`` file (written by a file tool, or by a shell redirect, tee or
inline ``Path``/``open`` call whose command contains the function definitions) under one of the roots in ``PYTHON_CHECK_ROOTS``
(colon-separated; default ``~/10_Projects:~/30_Codes``) it reports, for the lines the edit wrote:
ruff findings, public functions without a docstring, legacy global NumPy random calls, and
``sys.path`` edits. Findings go back to the model as additionalContext; with none it prints
nothing. It never blocks: the edit has already happened.

A candidate that was not adopted (the sessions it was meant for needed no reminder): only the benchmark's arm B6 runs it.
Known limits: it can report on a file that a shell command only reads, on untouched copies of a ``replace_all`` text
and on inner functions, and it misses syntax errors in files written by the shell.
"""

import ast
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

BASH_TARGET = re.compile(
    r"(?:>>?|\btee\b(?:\s+-a)?)\s*['\"]?([^\s'\"|;&<>()]+\.py)\b|(?:Path|open)\(\s*['\"]([^'\"]+\.py)['\"]"
)
LEGACY_OK = {"default_rng", "Generator", "SeedSequence", "PCG64", "PCG64DXSM", "Philox", "SFC64", "BitGenerator"}


def edited_ranges(tool: str, inp: dict, text: str) -> list[tuple[int, int]] | None:
    """Line ranges (1-based, inclusive) the edit wrote; None means the whole file.

    Parameters
    ----------
    tool : str
        Tool name from the hook input (Write, Edit, MultiEdit).
    inp : dict
        The tool's input.
    text : str
        The file content after the edit.

    Returns
    -------
    list of (int, int) or None
        Ranges of written lines, or None when the whole file counts as written. Lines copied unchanged
        from old_string (anchors) do not count. A deletion writes no
        lines; a replacement text that occurs more than once (without replace_all) cannot be placed
        and is skipped, so the hook stays silent rather than report on code the edit did not write.
    """
    if tool == "Write":
        return None
    edits = inp.get("edits", []) if tool == "MultiEdit" else [inp]
    ranges = []
    for e in edits:
        new = e.get("new_string", "")
        if not new:
            continue
        starts = [i for i in range(len(text)) if text.startswith(new, i)] if new.strip() else []
        if len(starts) > 1 and not e.get("replace_all"):
            continue
        # Lines the edit only retyped (anchors copied from old_string) are not written code.
        ops = difflib.SequenceMatcher(None, e.get("old_string", "").splitlines(), new.splitlines()).get_opcodes()
        changed = [(j1, j2) for tag, _, _, j1, j2 in ops if tag in ("replace", "insert")]
        for start in starts:
            first = text.count("\n", 0, start) + 1
            ranges += [(first + j1, first + j2 - 1) for j1, j2 in changed]
    return ranges


def touched(node: ast.AST, ranges: list[tuple[int, int]] | None) -> bool:
    """Whether a node's lines overlap the written ranges (always true for a whole-file write)."""
    if ranges is None:
        return True
    end = getattr(node, "end_lineno", node.lineno)
    return any(node.lineno <= b and a <= end for a, b in ranges)


def ast_findings(tree: ast.AST, ranges: list[tuple[int, int]] | None) -> list[str]:
    """Missing public docstrings, legacy NumPy random calls and sys.path edits in the written lines."""
    out = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith(("_", "test")):
            defined_here = ranges is None or any(a <= node.lineno <= b for a, b in ranges)
            if defined_here and ast.get_docstring(node) is None:
                out.append(f"line {node.lineno}: public function `{node.name}` has no docstring")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and touched(node, ranges):
            f = node.func
            base = f.value
            if (
                isinstance(base, ast.Attribute)
                and base.attr == "random"
                and isinstance(base.value, ast.Name)
                and base.value.id in {"np", "numpy"}
                and f.attr not in LEGACY_OK
            ):
                out.append(
                    f"line {node.lineno}: `{base.value.id}.random.{f.attr}` uses the legacy global RNG; use `np.random.default_rng(seed)`"
                )
            if (
                isinstance(base, ast.Attribute)
                and base.attr == "path"
                and isinstance(base.value, ast.Name)
                and base.value.id == "sys"
                and f.attr in {"append", "insert", "extend", "remove", "pop", "clear"}
            ):
                out.append(f"line {node.lineno}: `sys.path.{f.attr}`; install the module with `pip install -e` instead")
    return out


def ruff_findings(path: Path, ranges: list[tuple[int, int]] | None, syntax_only: bool = False) -> list[str]:
    """Ruff findings inside the written lines (only syntax errors when ``syntax_only``); empty without ruff."""
    exe = shutil.which("uvx")
    cmd = [exe, "ruff"] if exe else ([shutil.which("ruff")] if shutil.which("ruff") else None)
    if not cmd:
        return []
    try:
        r = subprocess.run(
            [*cmd, "check", "--no-fix", "--output-format", "json", "--quiet", str(path)],
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        items = json.loads(r.stdout or "[]")
    except (subprocess.TimeoutExpired, json.JSONDecodeError, OSError):
        return []
    out = []
    for it in items:
        row = it["location"]["row"]
        syntax = it.get("code") in (None, "invalid-syntax")  # ruff's label for a syntax error
        if (syntax or not syntax_only) and (ranges is None or any(a <= row <= b for a, b in ranges)):
            out.append(f"line {row}: {it['message']}" if syntax else f"line {row}: ruff {it['code']} {it['message']}")
    return out


def bash_targets(cmd: str, cwd: str) -> dict[Path, str]:
    """Python files a shell command wrote through a redirect, tee, or an inline ``Path(...)``/``open(...)``.

    Parameters
    ----------
    cmd : str
        The Bash command.
    cwd : str
        The session's working folder, for relative targets.

    Returns
    -------
    dict
        Resolved target path to the command text (the source of the code it wrote).
    """
    out = {}
    for m in BASH_TARGET.finditer(cmd):
        out[(Path(cwd) / (m.group(1) or m.group(2))).resolve()] = cmd
    return out


def bash_ranges(tree: ast.AST, cmd: str) -> list[tuple[int, int]]:
    """Line spans of the functions whose definition appears in the command text."""
    return [
        (n.lineno, n.end_lineno or n.lineno)
        for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        and re.search(rf"\bdef\s+{re.escape(n.name)}\s*\(", cmd)
    ]


def main() -> None:
    data = json.load(sys.stdin)
    tool, inp = data.get("tool_name", ""), data.get("tool_input") or {}
    if tool == "Bash":
        targets = bash_targets(inp.get("command") or "", data.get("cwd") or os.getcwd())
    else:
        f = inp.get("file_path") or ""
        targets = {Path(f).resolve(): None} if f.endswith(".py") else {}
    roots = [
        Path(r).expanduser().resolve()
        for r in (os.environ.get("PYTHON_CHECK_ROOTS") or "~/10_Projects:~/30_Codes").split(":")
        if r
    ]
    report = []
    for path, cmd in targets.items():
        if not any(path.is_relative_to(r) for r in roots):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, ValueError):
            continue
        ranges = edited_ranges(tool, inp, text) if cmd is None else None
        try:
            tree = ast.parse(text)
        except SyntaxError:  # report a syntax error inside the written lines; the other checks need a parse
            found = ruff_findings(path, ranges, syntax_only=True) if cmd is None and ranges != [] else []
            if found:
                report.append(f"python check of {path}:\n" + "\n".join(f"- {x}" for x in found))
            continue
        if cmd is not None:
            ranges = bash_ranges(tree, cmd)
        if ranges is not None and not ranges:
            continue  # nothing placeable was written (a deletion, or a shell edit without a definition)
        found = ast_findings(tree, ranges) + ruff_findings(path, ranges)
        if found:
            report.append(f"python check of {path} (lines this edit wrote):\n" + "\n".join(f"- {x}" for x in found))
    if not report:
        return
    ctx = "\n".join(report) + "\nFix these in the code you wrote; a file's own established style still wins."
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": ctx}}))


if __name__ == "__main__":
    main()
