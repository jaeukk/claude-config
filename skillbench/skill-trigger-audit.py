#!/usr/bin/env python3
"""Measure from session logs how often each skill was loaded when its work happened.

The observational half of Vercel's skills-vs-AGENTS.md eval
(https://vercel.com/blog/agents-md-outperforms-skills-in-our-agent-evals): there,
the skill was never invoked in 56% of the cases that needed it. Here, a "case" is
one session that performed an action a skill claims (an edit of a daily research
note, a Python file, a Zotero API call, ...). For each case it records whether the
skill was loaded before the first such action, only after it, or never, and how
(the model chose it, the user typed /skill, or the model read SKILL.md).

Reads Claude Code transcripts (~/.claude/projects), Codex rollouts
(~/.codex/sessions) and agy conversations (~/.gemini/antigravity-cli/conversations). Writes cases.csv, loads.csv and summary.md to --out.
Shell commands are matched as text, so a command that only mentions a file or a program can count as using it.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sqlite3
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from multiprocessing import Pool
from pathlib import Path

HOME = Path.home()

# Skill -> what counts as doing that skill's work. "path" is matched against files
# the agent edited, "cmd" against shell commands, "tool" against tool-name prefixes.
TRIGGERS: dict[str, dict[str, str]] = {
    "research-note": {"path": r"/10_ResearchNotes/.*\.md$|/30_Literature/.*\.md$|/ResearchPlan\.md$"},
    "manuscript": {"path": r"/40_Manuscripts?/.*\.(tex|bib)$"},
    # Coding standards count only for research code, not throwaway /tmp or scratchpad scripts.
    "python-guidelines": {"path": r"/(10_Projects|30_Codes)/.*\.(py|ipynb)$"},
    "cpp-guidelines": {"path": r"/(10_Projects|30_Codes)/.*(\.(cpp|cc|cxx|hpp|hh|h)|/CMakeLists\.txt)$"},
    # Direct Zotero API calls (the skill's recipes); the zotero MCP read tools need no skill.
    "zotero-obsidian-sync": {"cmd": r"(localhost|127\.0\.0\.1):23119"},
    "orca-cli": {"cmd": r"(^|[;&|(]\s*|\n\s*)orca(-ide)?\s+[a-z]"},
    "sim-tracker": {"cmd": r"\b(qstat|squeue|sacct)\b"},  # weak: also matches ad hoc queue checks
}
COMPILED = {s: {k: (re.compile(v) if k != "tool" else v) for k, v in t.items()} for s, t in TRIGGERS.items()}
LATEX = re.compile(
    r"\$\$|\\(frac|alpha|beta|gamma|delta|lambda|sigma|phi|psi|omega|sum|int|sqrt|mathrm|"
    r"mathbf|langle|rangle|partial|nabla|cdot|approx|leq|geq|infty|rho|chi|theta|mu|nu|epsilon)\b"
)
CODE = re.compile(r"```.*?```|`[^`\n]*`", re.DOTALL)
SLASH = re.compile(r"<command-name>/([\w:.-]+)</command-name>")
SKILL_READ = re.compile(r"skills/([\w.-]+)/SKILL\.md")
PATCH_FILE = re.compile(r"\*\*\* (?:Update|Add) File: (.+?)(?:\\n|\n|\"|$)")
# Files a shell command writes: redirect or tee targets (heredoc appends included).
SHELL_WRITE = re.compile(r"(?:>>?|\btee\b(?:\s+-a)?)\s*['\"]?([^\s'\"|;&<>()]+\.[A-Za-z]+)\b")
# Path rules that stand for a skill: loading the rule counts as loading the skill's core.
RULE_SKILL = {"python-core.md": "python-guidelines", "cpp-core.md": "cpp-guidelines"}


@dataclass(slots=True)
class Session:
    """Everything one transcript says about skills.

    Attributes
    ----------
    venue : str
        "claude" or "codex".
    kind : str
        "main" or "subagent" (Claude); "cli", "exec", "vscode", ... (Codex source).
    file, date, cwd : str
        Transcript path, YYYY-MM-DD of its first event, working directory.
    loads : list of (int, str, str)
        (event index, skill, how) with how in {"model", "user", "read"}.
    actions : dict of str to (int, str)
        Skill -> (event index, evidence) of the first action that skill covers.
    latex_turns : int
        Assistant text blocks (code stripped) containing LaTeX markup; Claude only.
    """

    venue: str
    kind: str
    file: str
    date: str = ""
    cwd: str = ""
    loads: list = field(default_factory=list)
    actions: dict = field(default_factory=dict)
    latex_turns: int = 0


def _bare(name: str) -> str:
    """Strip a plugin prefix ("ponytail:ponytail" -> "ponytail")."""
    return name.split(":")[-1]


def _action(s: Session, i: int, path: str = "", cmd: str = "", tool: str = "") -> None:
    """Record event i as the first action of every skill whose trigger it matches."""
    path = path.replace("\\", "/")
    for skill, t in COMPILED.items():
        if skill in s.actions:
            continue
        if (
            (path and "path" in t and t["path"].search(path))
            or (cmd and "cmd" in t and t["cmd"].search(cmd))
            or (tool and "tool" in t and tool.startswith(t["tool"]))
        ):
            s.actions[skill] = (i, (path or cmd or tool)[:160].replace("\n", " "))


def _command(s: Session, i: int, cmd: str, cwd: str) -> None:
    """Record what a shell command does: skills it reads, the command itself, and the files it writes."""
    written = [os.path.normpath(os.path.join(cwd or "/", t)) for t in SHELL_WRITE.findall(cmd)]
    if not any(SKILL_READ.search(w) for w in written):
        s.loads += [(i, m.group(1), "read") for m in SKILL_READ.finditer(re.sub(r"\\+", "/", cmd))]
    _action(s, i, cmd=cmd)
    for path in written:
        _action(s, i, path=path)


def _record(line: str) -> dict:
    """Return the JSON object on a transcript line, or {} for a broken or foreign line."""
    try:
        d = json.loads(line)
    except json.JSONDecodeError:
        return {}
    return d if isinstance(d, dict) else {}


def scan_claude(path: str) -> Session:
    """Parse one Claude Code transcript (main session or subagent)."""
    s = Session("claude", "subagent" if "subagents" in Path(path).parts else "main", path)
    calls, failed, i = {}, set(), 0  # Skill call id -> its load; ids of failed calls; running number of the event
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            i += 1
            if '"nested_memory"' in line:
                att = _record(line).get("attachment") or {}
                skill = RULE_SKILL.get(str(att.get("path", "")).replace("\\", "/").rsplit("/", 1)[-1])
                if att.get("type") == "nested_memory" and skill:
                    s.loads.append((i, skill, "rule"))
                continue
            if '"assistant"' not in line and '"user"' not in line:
                continue
            d = _record(line)
            if d.get("type") not in ("assistant", "user") or not isinstance(d.get("message"), dict):
                continue
            if not s.date and d.get("timestamp"):
                s.date, s.cwd = d["timestamp"][:10], d.get("cwd", "")
            content = d["message"].get("content")
            if isinstance(content, str):
                content = [{"type": "text", "text": content}]
            for c in (c for c in content or [] if isinstance(c, dict)):
                i += 1
                if c.get("type") == "tool_result" and c.get("is_error"):
                    failed.add(c.get("tool_use_id"))
                if d["type"] == "user" and c.get("type") == "text":
                    for m in SLASH.finditer(c.get("text", "")):
                        s.loads.append((i, _bare(m.group(1)), "user"))
                elif d["type"] == "assistant" and c.get("type") == "text":
                    if LATEX.search(CODE.sub("", c.get("text", ""))):
                        s.latex_turns += 1
                elif c.get("type") == "tool_use":
                    name, inp = c.get("name", ""), c.get("input") or {}
                    if name == "Skill":
                        calls[c.get("id")] = (i, _bare(str(inp.get("skill", ""))), "model")
                        s.loads.append(calls[c.get("id")])
                    elif name == "Read" and (m := SKILL_READ.search(str(inp.get("file_path", "")).replace("\\", "/"))):
                        s.loads.append((i, m.group(1), "read"))
                    elif name in ("Edit", "Write", "NotebookEdit", "MultiEdit"):
                        _action(
                            s,
                            i,
                            path=str(inp.get("file_path") or inp.get("notebook_path") or ""),
                        )
                    elif name == "Bash":
                        _command(s, i, str(inp.get("command", "")), d.get("cwd") or s.cwd)
                    else:
                        _action(s, i, tool=name)
    s.loads = [x for x in s.loads if x not in [calls[k] for k in failed & set(calls)]]
    return s


def scan_codex(path: str) -> Session:
    """Parse one Codex rollout; skills load by reading SKILL.md, edits go through apply_patch."""
    s = Session("codex", "?", path)
    with open(path, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            if i == 0 and '"session_meta"' in line:
                try:
                    p = json.loads(line)["payload"]
                    src = p.get("source", "?")  # a dict such as {"subagent": ...} for spawned agents
                    s.kind = src if isinstance(src, str) else "subagent"
                    s.cwd, s.date = p.get("cwd", ""), p.get("timestamp", "")[:10]
                except (json.JSONDecodeError, KeyError, AttributeError):
                    pass
                continue
            if '"function_call"' not in line and '"custom_tool_call"' not in line:
                continue
            p = _record(line).get("payload")
            if not isinstance(p, dict) or p.get("type") not in ("function_call", "custom_tool_call"):
                continue
            text = str(p.get("input") or p.get("arguments") or "")
            for m in PATCH_FILE.finditer(text):
                _action(s, i, path=os.path.normpath(os.path.join(s.cwd or "/", m.group(1).strip())))
            if "*** Begin Patch" not in text:  # what a patch writes is neither run nor read
                args = _record(text)  # {} when the input is a script instead of JSON arguments
                cmd = args.get("cmd") or args.get("command") or text
                _command(s, i, cmd if isinstance(cmd, str) else " ".join(map(str, cmd)), args.get("workdir") or s.cwd)
    return s


AGY_CALL = re.compile(r"(view_file|read_file|edit_file|write_file|write_to_file|run_command)[\s\S]{1,6}?(\{\")")


def scan_agy(path: str) -> Session:
    """Parse one agy conversation database.

    Each step's payload is a protobuf blob without a published schema; tool calls sit
    in it as a tool name followed by a JSON argument object, which is decoded in place.
    The date is the database's last change, since no start time is readable.
    """
    s = Session("agy", "all", path)
    s.date = datetime.fromtimestamp(Path(path).stat().st_mtime).strftime("%Y-%m-%d")
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        rows = con.execute("select idx, step_payload from steps order by idx").fetchall()
    except sqlite3.Error:
        return s
    dec = json.JSONDecoder()
    for i, blob in rows:
        if not isinstance(blob, bytes):
            continue
        t = blob.decode("utf-8", errors="replace")
        for m in AGY_CALL.finditer(t):
            try:
                args, _ = dec.raw_decode(t, m.start(2))
            except json.JSONDecodeError:
                continue
            if not isinstance(args, dict):
                continue
            name = m.group(1)
            if name == "run_command":
                _command(s, i, str(args.get("CommandLine", "")), str(args.get("Cwd") or ""))
                continue
            f = str(args.get("AbsolutePath") or args.get("Path") or args.get("TargetFile") or "")
            if name in ("view_file", "read_file"):
                s.loads += [(i, r.group(1), "read") for r in SKILL_READ.finditer(f.replace("\\", "/"))]
            else:
                _action(s, i, path=f)
    return s


def _born(skill: str) -> str:
    """Date (YYYY-MM-DD) the skill's SKILL.md was added to the ~/.claude git repo; "" if untracked."""
    r = subprocess.run(
        [
            "git",
            "-C",
            str(HOME / ".claude"),
            "log",
            "--diff-filter=A",
            "--format=%ad",
            "--date=short",
            "--",
            f"skills/{skill}/SKILL.md",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return (r.stdout.split() or [""])[-1]


def classify(s: Session, skill: str, at: int) -> tuple[str, str]:
    """Return (timing, how) for the skill's first load relative to its first action at index ``at``."""
    first = next(((i, how) for i, sk, how in s.loads if sk == skill), None)
    if first is None:
        return "never", ""
    return ("before" if first[0] <= at else "after"), first[1]


def main() -> None:
    """Scan the three venues, write cases.csv / loads.csv / summary.md to --out."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, required=True, help="output directory (created)")
    ap.add_argument("--since", default="", help="only sessions starting on or after this YYYY-MM-DD")
    ap.add_argument("--jobs", type=int, default=8)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)

    claude = sorted(
        str(p)
        for p in (HOME / ".claude/projects").glob("**/*.jsonl")
        if "-cache-skillbench-" not in p.parts[len((HOME / ".claude/projects").parts)]  # benchmark cells
    )
    codex = sorted(str(p) for p in (HOME / ".codex/sessions").glob("*/*/*/*.jsonl"))
    agy = sorted(str(p) for p in (HOME / ".gemini/antigravity-cli/conversations").glob("*.db"))
    with Pool(a.jobs) as pool:
        sessions = (
            pool.map(scan_claude, claude, chunksize=4)
            + pool.map(scan_codex, codex, chunksize=4)
            + pool.map(scan_agy, agy, chunksize=4)
        )
    sessions = [s for s in sessions if s.date >= a.since]
    born = {sk: _born(sk) for sk in TRIGGERS}

    cases = []
    for s in sessions:
        for skill, (at, ev) in s.actions.items():
            if s.date < born[skill]:  # the skill did not exist yet
                continue
            timing, how = classify(s, skill, at)
            cases.append(
                {
                    "venue": s.venue,
                    "kind": s.kind,
                    "date": s.date,
                    "skill": skill,
                    "timing": timing,
                    "how": how,
                    "evidence": ev,
                    "cwd": s.cwd,
                    "file": s.file,
                }
            )
    with open(a.out / "cases.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["venue", "kind", "date", "skill", "timing", "how", "evidence", "cwd", "file"])
        w.writeheader()
        w.writerows(cases)

    loads = Counter(
        (s.venue, s.kind, sk, how)
        for s in sessions  # once per session
        for sk, how in {(sk, how) for _, sk, how in s.loads}
    )
    with open(a.out / "loads.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["venue", "kind", "skill", "how", "sessions"])
        w.writerows([*k, n] for k, n in sorted(loads.items()))

    # summary: trigger table per (venue, kind group, skill)
    def group(s_kind: str, venue: str) -> str:
        if venue in ("claude", "agy"):
            return s_kind
        return "interactive" if s_kind in ("cli", "vscode") else "dispatched"

    tab: dict = defaultdict(Counter)
    for c in cases:
        key = (c["venue"], group(c["kind"], c["venue"]), c["skill"])
        tab[key][c["timing"]] += 1
        tab[key]["n"] += 1
    lines = [
        f"# Skill trigger audit (sessions since {a.since or 'start'})",
        "",
        (
            f"Sessions scanned: Claude {sum(s.venue == 'claude' for s in sessions)}, "
            f"Codex {sum(s.venue == 'codex' for s in sessions)}, "
            f"agy {sum(s.venue == 'agy' for s in sessions)}."
        ),
        "",
        "| venue | sessions | skill | cases | loaded before | only after | never | never % |",
        "|---|---|---|---:|---:|---:|---:|---:|",
    ]
    for (v, g, sk), c in sorted(tab.items()):
        lines.append(
            f"| {v} | {g} | {sk} | {c['n']} | {c['before']} | {c['after']} | {c['never']} | "
            f"{100 * c['never'] / c['n']:.0f}% |"
        )
    main_claude = [s for s in sessions if s.venue == "claude" and s.kind == "main"]
    mu = [s for s in main_claude if any(sk == "math-unicode" for _, sk, _ in s.loads)]
    lines += [
        "",
        "## LaTeX in terminal replies (Claude main sessions)",
        "",
        (
            f"Sessions with LaTeX markup outside code: {sum(s.latex_turns > 0 for s in main_claude)} "
            f"of {len(main_claude)}; math-unicode loaded in {len(mu)} sessions, "
            f"{sum(s.latex_turns > 0 for s in mu)} of which still had LaTeX."
        ),
    ]
    (a.out / "summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
