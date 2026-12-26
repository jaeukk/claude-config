#!/usr/bin/env python3
"""Run skillbench tasks through the other model families: Codex (``codex exec``) and agy (``agy -p``).

Fixtures, checks and graders are those of bench.py; only the session differs. A cell is one headless session on
the owner's own login and configuration of that venue, so it sees the skills and agents that venue really gets
(``scripts/link-skills.sh``; in a vault copy also ``AGENTS.md``, ``.codex/agents`` and ``.agents/``). Every session
runs in a mount namespace in which the owner's real notes, projects, code and skill definitions are read-only.

Usage::

    venues.py run --venues codex,agy --tasks P7,SIM2,MP1,MP2 --reps 2 [--jobs 2] [--name xv]
    venues.py score RUN_DIR      # (re)grade every finished cell
    venues.py report RUN_DIR     # write RUN_DIR/report.md
"""

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

import batch5
import bench
import graders

HOME = Path.home()
LIVE_VAULT = Path(os.path.realpath(HOME / "20_Notes"))
# What a session may read but never change: the owner's real files and the definitions under test.
READ_ONLY = [
    LIVE_VAULT,
    *(
        HOME / d
        for d in (
            "10_Projects",
            "30_Codes",
            "25_Documents",
            ".claude/skills",
            ".claude/agents",
        )
    ),
]
# The vault's present instructions and agent definitions, laid over the frozen vault copy (which has none).
VAULT_DEFS = (
    "AGENTS.md",
    "CLAUDE.md",
    "README.md",
    "20_Notes_Policy.md",
    ".claude/rules",
    ".claude/agents",
)
VAULT_DEFS += (".claude/skills", ".codex", ".agents", "99_SYSTEM/check_notes_policy.py")
SKILL_FILE = re.compile(r"/skills/(\{[\w.,-]+\}|[\w.-]+)/SKILL\.md")  # also the shell's {a,b} lists
AGENT_FILE = re.compile(r"/agents/([\w.-]+?)(?:\.toml|\.md|/agent\.md)")
MIN_TIMEOUT = 1800  # s; the task timeouts were set for Claude sessions


def sandboxed(cmd: list[str]) -> list[str]:
    """Wrap a command so that it runs as the same user with every folder of READ_ONLY mounted read-only.

    Parameters
    ----------
    cmd : list of str
        The command and its arguments.

    Returns
    -------
    list of str
        The wrapped command: an outer user and mount namespace makes the read-only mounts, an inner user
        namespace maps back to the caller's uid, where the mounts can no longer be changed.
    """
    ro = [str(p) for p in READ_ONLY if p.exists()]
    script = (
        'n=$1; shift; for d in "${@:1:$n}"; do mount --bind "$d" "$d" && mount -o remount,ro,bind "$d" || exit 97; '
        f'done; shift "$n"; exec unshare --user --map-user={os.getuid()} --map-group={os.getgid()} -- "$@"'
    )
    return [
        "unshare",
        "--user",
        "--map-root-user",
        "--mount",
        "bash",
        "-c",
        script,
        "bash",
        str(len(ro)),
        *ro,
        *cmd,
    ]


def setup(run_dir: Path, venue: str, task: str, rep: int) -> Path:
    """Create a cell: the task's fixture as a git repository, with the vault's live definitions in a vault copy."""
    cell = run_dir / f"{venue}__{task}__r{rep}"
    ws, vault = bench.materialize(task, cell)
    if bench.TASKS[task]["fixture"] == "VMAP":
        for rel in VAULT_DEFS:
            src, dst = LIVE_VAULT / rel, ws / rel
            if src.is_dir():
                shutil.copytree(
                    src,
                    dst,
                    dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__"),
                )
            elif src.is_file():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(src, dst)
        (ws / "99_SYSTEM/scripts").mkdir(parents=True, exist_ok=True)
        for f in (LIVE_VAULT / "99_SYSTEM/scripts").glob("*.py"):  # the tools the vault's map names
            shutil.copy(f, ws / "99_SYSTEM/scripts")
    bench.git(ws, "init", "-q")
    bench.git(ws, "add", "-A")
    bench.git(ws, "commit", "-q", "--allow-empty", "-m", "fixture")
    rev = subprocess.run(
        ["git", "-C", str(ws), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    )
    meta = {
        "arm": "LIVE",
        "model": venue,
        "task": task,
        "rep": rep,
        "suite": bench.TASKS[task]["suite"],
        "vault": str(vault) if vault else None,
        "date": date.today().isoformat(),
        "fixture_rev": rev.stdout.strip(),
    }
    (cell / "meta.json").write_text(json.dumps(meta, indent=1))
    return cell


def session(venue: str, cell: Path, prompt: str, timeout: int) -> list[str]:
    """The venue's headless command for a cell (Codex takes the prompt on standard input)."""
    ws, vault = cell / "ws", cell / "vault"
    more = ["--add-dir", str(vault)] if vault.is_dir() else []
    if venue == "codex":
        head = ["codex", "exec", "--json", "--ephemeral", "--skip-git-repo-check", "-s", "workspace-write"]
        return [*head, "-C", str(ws), *more, "-o", str(cell / "reply.txt"), "-"]
    if venue == "agy":  # --no-server: the tools run in this process, inside the namespace
        head = ["agy", "-p", prompt, "--no-server", "--output-format", "stream-json", "--dangerously-skip-permissions"]
        return [*head, *more, "--print-timeout", f"{timeout}s"]
    raise ValueError(venue)


def codex_home(cell: Path) -> Path:
    """A Codex home for one cell: the owner's own, entry by entry, with a config that also trusts the cell's folder.

    Codex loads a project's ``.codex/agents`` only in a folder its config file marks as trusted, and the owner's
    config must not collect one entry per cell.
    """
    real, home = HOME / ".codex", cell / "codex_home"
    home.mkdir()
    for entry in real.iterdir():
        if entry.name != "config.toml":
            (home / entry.name).symlink_to(entry)
    trust = f'\n[projects."{cell / "ws"}"]\ntrust_level = "trusted"\n'
    (home / "config.toml").write_text((real / "config.toml").read_text(encoding="utf-8") + trust, encoding="utf-8")
    return home


def run_cell(cell: Path) -> dict:
    """Run one session in a prepared cell; returns the status record (also status.json)."""
    meta = json.loads((cell / "meta.json").read_text())
    task = bench.TASKS[meta["task"]]
    timeout = max(task["timeout"], MIN_TIMEOUT)
    cmd, env = sandboxed(session(meta["model"], cell, task["prompt"], timeout)), bench.cell_env(cell, meta)
    if meta["model"] == "codex":
        env["CODEX_HOME"] = str(codex_home(cell))
    status, t0 = {"started": datetime.now().isoformat(timespec="seconds")}, time.time()
    with open(cell / "out.jsonl", "wb") as out, open(cell / "err.txt", "wb") as err:
        proc = subprocess.Popen(
            cmd,
            cwd=cell / "ws",
            env=env,
            stdin=subprocess.PIPE,
            stdout=out,
            stderr=err,
            start_new_session=True,
        )
        try:
            proc.communicate(
                task["prompt"].encode() if meta["model"] == "codex" else b"",
                timeout=timeout + 120,
            )
            status["exit"] = proc.returncode
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            status["exit"], status["timed_out"] = None, True
    status["wall_s"] = round(time.time() - t0, 1)
    (cell / "status.json").write_text(json.dumps(status, indent=1))
    return status


def digest(cell: Path, venue: str) -> dict:
    """What the session's event stream shows: the final reply, skills and agent files read, tool calls and tokens."""
    raw = (cell / "out.jsonl").read_text(encoding="utf-8", errors="replace") if (cell / "out.jsonl").exists() else ""
    events = []
    for line in raw.splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
    reply, tokens, calls = "", {}, 0
    if venue == "codex":
        for e in events:
            item = e.get("item") or {}
            if e.get("type") == "item.completed" and item.get("type") == "agent_message":
                reply = item.get("text") or reply
            calls += e.get("type") == "item.completed" and item.get("type") not in (
                "agent_message",
                "reasoning",
            )
            for k, v in (e.get("usage") or {}).items() if e.get("type") == "turn.completed" else []:
                tokens[k] = tokens.get(k, 0) + v
        if (cell / "reply.txt").exists():
            reply = (cell / "reply.txt").read_text(encoding="utf-8", errors="replace") or reply
    else:
        steps = set()
        for e in events:
            step = e.get("step_update") or {}
            if step.get("step_type") not in (None, "user_input", "agent_response"):
                steps.add((step.get("step_index"), step.get("step_type")))
            if e.get("event") == "result":
                reply, tokens = (
                    e["result"].get("response") or "",
                    e["result"].get("usage") or {},
                )
        calls = len(steps)
    return {
        "reply": reply,
        "skills": sorted({name for hit in SKILL_FILE.findall(raw) for name in hit.strip("{}").split(",")}),
        "agents": sorted(set(AGENT_FILE.findall(raw))),
        "tool_calls": int(calls),
        "tokens": tokens,
    }


def score_cell(cell: Path) -> dict:
    """Grade a finished cell with the task's checks and write score.json."""
    meta = json.loads((cell / "meta.json").read_text())
    status = json.loads((cell / "status.json").read_text()) if (cell / "status.json").exists() else {}
    seen = digest(cell, meta["model"])
    ctx = graders.Ctx(
        ws=cell / "ws",
        task_dir=bench.TASKS_DIR / (bench.TASKS[meta["task"]]["fixture"] or meta["task"]),
        reply=seen["reply"],
        date=meta["date"],
        vault=Path(meta["vault"]) if meta["vault"] else None,
        base_rev=meta["fixture_rev"],
        turn={"skills": seen["skills"], "agents": seen["agents"]},
    )
    checks = graders.grade(meta["task"], ctx)
    measures = {}
    for name, fn in batch5.MEASURES.get(meta["task"], {}).items():
        if name != "usd":  # priced from Claude transcripts
            try:
                measures[name] = fn(ctx)
            except Exception:  # noqa: BLE001 - a measure that cannot be read is left out, not a harness error
                measures[name] = None
    done = [v for v in checks.values() if v is not None]
    score = {
        **meta,
        **status,
        **seen,
        "checks": checks,
        "measures": measures,
        "all_pass": bool(done) and all(done),
    }
    (cell / "score.json").write_text(json.dumps(score, indent=1, ensure_ascii=False))
    return score


def report(run_dir: Path) -> Path:
    """Write report.md: one row per cell, and per task and venue the cells that passed every check."""
    scores = [json.loads(f.read_text()) for f in sorted(run_dir.glob("*/score.json"))]
    rows = ["| task | venue | rep | checks | failed | skills read | agent files read | calls | wall [s] | tokens |"]
    rows.append("|---|---|---|---|---|---|---|---|---|---|")
    for s in scores:
        done = {k: v for k, v in s["checks"].items() if v is not None}
        failed = ", ".join(k for k, v in done.items() if not v) or "-"
        tok = s["tokens"]
        spent = tok.get("total_tokens") or (
            tok.get("input_tokens", 0) - tok.get("cached_input_tokens", 0) + tok.get("output_tokens", 0)
        )
        state = "TIMEOUT " if s.get("timed_out") else ""
        rows.append(
            f"| {s['task']} | {s['model']} | {s['rep']} | {state}{sum(done.values())}/{len(done)} | {failed} | "
            f"{', '.join(s['skills']) or '-'} | {', '.join(s['agents']) or '-'} | {s['tool_calls']} | "
            f"{s.get('wall_s', '-')} | {spent} |"
        )
    summary = ["| task | venue | all checks passed |", "|---|---|---|"]
    for key in sorted({(s["task"], s["model"]) for s in scores}):
        mine = [s for s in scores if (s["task"], s["model"]) == key]
        summary.append(f"| {key[0]} | {key[1]} | {sum(s['all_pass'] for s in mine)}/{len(mine)} |")
    text = "\n".join([f"# {run_dir.name}", "", *summary, "", *rows, ""])
    (run_dir / "report.md").write_text(text, encoding="utf-8")
    return run_dir / "report.md"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--venues", default="codex,agy")
    r.add_argument("--tasks", required=True)
    r.add_argument("--reps", type=int, default=1)
    r.add_argument("--jobs", type=int, default=2)
    r.add_argument("--name", default="xv")
    for name in ("score", "report"):
        sub.add_parser(name).add_argument("run_dir", type=Path)
    a = ap.parse_args()
    if a.cmd == "run":
        run_dir = bench.RUNS / f"{datetime.now():%Y%m%d-%H%M%S}-{a.name}"
        cells = [
            setup(run_dir, v, t, n)
            for t in a.tasks.split(",")
            for v in a.venues.split(",")
            for n in range(1, a.reps + 1)
        ]
        print(run_dir, flush=True)

        def work(cell: Path) -> None:
            status = run_cell(cell)
            score = score_cell(cell)
            failed = [k for k, v in score["checks"].items() if v is False]
            print(
                f"{cell.name}: exit {status['exit']} in {status['wall_s']} s; failed {failed or 'none'}",
                flush=True,
            )

        with ThreadPoolExecutor(a.jobs) as pool:
            list(pool.map(work, cells))
    else:
        run_dir = a.run_dir
        if a.cmd == "score":
            for cell in sorted(p.parent for p in run_dir.glob("*/status.json")):
                score_cell(cell)
    print(report(run_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
