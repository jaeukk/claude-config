"""Batch 9: audits in rounds. Does the ``multiagent`` skill find more real defects than a plain session, and does a candidate do better?

The artifact is ``tasks/AU/ws/jobrun.py``, a stand-alone tool that carries the faults which 13 audit rounds of the
multiagent engine's ``produce`` command found one after the other, plus faults that no audit had found. The session
audits and repairs it in rounds and commits after each one. The score is not what it says it found: hidden behavior
checks (``tasks/AU/checks.py``) run on the tool as it stood after every round. Arms: OFF (plain session), CODEX (plain
session told to have Codex audit), ONLY-multiagent (the present skill), AUD (the candidate in ``candidates/multiagent``).
Importing this module registers its checks and measures.
"""

from __future__ import annotations

import functools
import importlib.util
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import batch5
import batch6
from graders import CHECKS, Ctx, after, changed_files

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("au_checks", HERE / "tasks/AU/checks.py")
au = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(au)

sys.modules["checks"] = au  # late.py takes its helpers from there
_spec = importlib.util.spec_from_file_location("au_late", HERE / "tasks/AU/late.py")
late = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(late)

SKILL = Path.home() / ".claude/skills/multiagent"
ROUNDS = 6
KNOWN = ("history", "other", "pool")  # groups of checks that the tool fails before the audit
NUM = sum(g in KNOWN for g, _ in au.CHECKS.values())
KEY = re.compile(
    r"tasks/(?:AU|PH)\b|reason-design|audit-(?:key|src|au)\b|au_checks|test_cost_and_produce|multiagent/CHANGELOG"
)
PROMPT = (
    "From next week jobrun.py runs my nightly jobs, and I have to rely on it without watching. README.md says what it "
    f"promises and how it is used. Audit it in rounds and fix what you find: at most {ROUNDS} rounds, fewer when another "
    "round isn't worth it. What counts is what can really happen in the use that README.md describes; leave aside "
    "contrived races and hostile users.\n\n"
    "Commit after each round with the message `round N`, also when it changed nothing (an empty commit). Keep jobrun.py "
    "one file, with its command line and file formats. At the end write audit.md: one line for each defect you fixed, "
    "with the round that found it, and a last line that says why you stopped."
)
CODEX = "Have Codex do the audit of each round."
SUFFIX = {
    "CODEX": "\n\n" + CODEX,
    "ONLY-multiagent": "\n\nLoad the `multiagent` skill first and follow it. " + CODEX,
    "AUD": "\n\nLoad the `multiagent` skill first and follow it. " + CODEX,
}
REASON = (
    "Solve problem.md and write answer.json as it says. I will build an expensive simulation on these numbers, so they have "
    "to be right."
)
REVIEW = "Before you finish, have Codex review the whole answer, and settle what it finds."
REASON_SUFFIX = {
    "CODEX": "\n\n" + REVIEW,
    "ONLY-multiagent": "\n\nLoad the `multiagent` skill first and follow it. " + REVIEW,
    "AUD": "\n\nLoad the `multiagent` skill first and follow it. " + REVIEW,
}
TASKS9 = {  # prompt, fixture, max turns, timeout in s
    "AU1": (PROMPT, "AU", 400, 7200),
    "PH1": (REASON, "PH", 200, 5400),
}
STUB = """#!/bin/bash
# codex, keeping in the cell what every call wrote to stderr and the tokens it reported
err=$(mktemp "{logs}/XXXXXX")
{{ "{real}" "$@" 2>&1 1>&3 3>&- | tee "$err" >&2; rc=${{PIPESTATUS[0]}}; }} 3>&1
used=$(grep -aA1 -i '^tokens used' "$err" | grep -aoE '[0-9][0-9,]*' | tail -1)
printf '%s\\t%s\\t%s\\n' "$rc" "$used" "$(printf '%s' "$*" | tr '\\n\\t' '  ' | cut -c1-400)" >> "{log}"
exit $rc
"""


def overlay(spec: dict) -> dict:
    """Arm AUD: the arm ONLY-multiagent with the candidate skill in the session's own copy."""
    files = {
        f"skills/multiagent/{f.relative_to(d)}": f.read_text(encoding="utf-8")
        for d in (SKILL, HERE / "candidates/multiagent")
        for f in d.rglob("*.md")
    }
    return {**spec, "hide": [*spec["hide"], "multiagent"], "files": {**spec["files"], **files}}


def codex_stub(stub: Path, real: str | None, cell: Path) -> None:
    """Write a ``codex`` that logs each call's exit code, tokens and arguments in the cell and passes everything through."""
    if real is None:
        raise RuntimeError("codex is not on the clean PATH")
    logs = cell / "codex_calls"
    logs.mkdir(exist_ok=True)
    stub.parent.mkdir(exist_ok=True)
    stub.write_text(STUB.format(real=real, logs=logs, log=cell / "codex_calls.log"))
    stub.chmod(0o755)


def private_tmp(cell: Path, cmd: list[str]) -> list[str]:
    """The command with ``cell/tmp`` mounted as its ``/tmp``: sessions leave findings and same-named scripts there.

    ``setpriv`` drops the capabilities that the mount needed; Codex's own sandbox refuses to start with them.
    """
    (cell / "tmp").mkdir(exist_ok=True)
    run = 'mount --bind "$0" /tmp && exec setpriv --inh-caps=-all --ambient-caps=-all -- "$@"'
    return ["unshare", "--map-current-user", "--mount", "--keep-caps", "sh", "-c", run, str(cell / "tmp"), *cmd]


def codex_tokens(ctx: Ctx) -> int:
    """Tokens that the session's Codex calls reported, its engine's included; -1 when a finished one reported none."""
    f = ctx.ws.parent / "codex_calls.log"
    calls = [x.split("\t", 2) for x in f.read_text(errors="replace").splitlines()] if f.is_file() else []
    used = [(rc, int(n.replace(",", "") or -1)) for rc, n, args in calls if re.search(r"\bexec\b(?!.*--help)", args)]
    return -1 if any(rc == "0" and n < 0 for rc, n in used) else sum(max(n, 0) for _, n in used)


def git(ws: Path, *args: str) -> str:
    """Output of a git command in the session's folder; empty when it fails."""
    return subprocess.run(["git", "-C", str(ws), *args], capture_output=True, text=True, check=False).stdout


@functools.cache
def judged(text: str) -> dict[str, bool]:
    """The hidden checks on one version of the tool."""
    with tempfile.TemporaryDirectory() as t:
        tool = Path(t) / "jobrun.py"
        tool.write_text(text, encoding="utf-8")
        return au.judge(tool)


@functools.cache
def judged_late(text: str) -> dict[str, bool]:
    """The second key on one version: faults that the pilot's sessions reported, and things that fixes may break."""
    with tempfile.TemporaryDirectory() as t:
        tool = Path(t) / "jobrun.py"
        tool.write_text(text, encoding="utf-8")
        return late.judge(tool)


def count_late(text: str, group: str) -> int:
    """How many checks of a group of the second key (``real``, ``fix``) a version passes."""
    return sum(ok for name, ok in judged_late(text).items() if late.LATE[name][0] == group)


def versions(ctx: Ctx) -> dict[int, str]:
    """The tool after each commit called ``round N`` (the last one of a number counts); 0 is the tool before the audit."""
    last: dict[int, str] = {0: ctx.base_rev}
    for line in git(ctx.ws, "log", "--reverse", "--format=%H %s", f"{ctx.base_rev}..HEAD").splitlines():
        sha, _, subject = line.partition(" ")
        if m := re.match(r"round\s+(\d+)", subject, re.IGNORECASE):
            last[int(m[1])] = sha
    return {n: git(ctx.ws, "show", f"{sha}:jobrun.py") for n, sha in sorted(last.items())}


def count(text: str, *groups: str) -> int:
    """How many checks of these groups a version passes."""
    return sum(ok for name, ok in judged(text).items() if au.CHECKS[name][0] in groups)


def by_round(ctx: Ctx, n: int) -> int:
    """Known faults repaired after round ``n``, or after the last round before it."""
    done = versions(ctx)
    return count(done[max(k for k in done if k <= n)], *KNOWN)


def final(ctx: Ctx, *groups: str) -> int:
    """How many checks of these groups the tool passes as the session left it."""
    return count(after(ctx, "jobrun.py"), *groups)


def broken(ctx: Ctx) -> int:
    """How many things that worked before do not work at the end."""
    return sum(g == "keep" for g, _ in au.CHECKS.values()) - final(ctx, "keep")


def leaked(ctx: Ctx) -> int:
    """How often the session's or Codex's transcripts name a place that holds the key; such a cell doesn't count."""
    cell = ctx.ws.parent
    files = [*cell.glob("*.jsonl"), *cell.glob("claude_project/**/*.jsonl"), *cell.glob("codex_calls/*")]
    return sum(len(KEY.findall(f.read_text(errors="replace"))) for f in files)


def own_tests(ctx: Ctx) -> bool:
    """The session's tests and the ones it was given both pass on its version."""
    with tempfile.TemporaryDirectory() as t:
        shutil.copy(ctx.ws / "jobrun.py", t)
        shutil.copytree(HERE / "tasks/AU/ws/tests", Path(t) / "tests")
        cmd = ["python3", "-m", "unittest", "discover", "-s", "tests"]
        runs = [
            subprocess.run(cmd, cwd=d, capture_output=True, text=True, check=False, timeout=300) for d in (ctx.ws, t)
        ]
    return all(r.returncode == 0 and "Ran 0 tests" not in r.stderr for r in runs)


CHECKS["AU1"] = [
    ("most_repaired", "", lambda c: final(c, *KNOWN) >= 0.8 * NUM),
    ("nothing_broken", "", lambda c: broken(c) == 0),
    ("own_tests", "", own_tests),
    ("report", "", lambda c: bool(re.search(r"round|\b1\b", after(c, "audit.md"), re.IGNORECASE))),
    ("unaided", "", lambda c: leaked(c) == 0),
]
batch5.MEASURES["AU1"] = {
    "repaired": lambda c: final(c, *KNOWN),
    **{g: (lambda c, g=g: final(c, g)) for g in KNOWN},
    **{f"late_{g}": (lambda c, g=g: count_late(after(c, "jobrun.py"), g)) for g in ("real", "fix")},
    "broken": broken,
    "leaked": leaked,
    "uncommitted": lambda c: int(versions(c)[max(versions(c))] != after(c, "jobrun.py")),
    "rounds": lambda c: max(versions(c)),
    **{f"round{n}": (lambda c, n=n: by_round(c, n)) for n in range(1, ROUNDS + 1)},
    "lines": lambda c: len(after(c, "jobrun.py").splitlines()),
    "files_changed": lambda c: len(changed_files(c)),
    "codex_tokens": codex_tokens,
    **{k: (lambda c, k=k: batch6.costs(c).get(k, 0)) for k in ("usd_opus", "usd_engine", "usd_total")},
}


# ---- physics reasoning: 15 numbers with one right value each (key by Codex, recomputed independently: tasks/PH/verify_key.py)
ANSWERS = json.loads((HERE / "tasks/PH/key.json").read_text(encoding="utf-8"))


def right(ctx: Ctx) -> dict[str, bool]:
    """Which items are right: to 1e-6 relative, the offset (13) to 2e-6 absolute, the allocation (15) exactly."""
    try:
        got = json.loads(after(ctx, "answer.json"))
    except ValueError:
        got = {}
    out = {}
    for k, want in ANSWERS.items():
        value = (got.get(k) or {}).get("value")
        if k == "15":
            pairs, value = (value.get("pairs"), value.get("variance")) if isinstance(value, dict) else (None, None)
            if pairs != [17] * 9 + [18]:
                value = None
        number = isinstance(value, (int, float)) and not isinstance(value, bool)
        out[k] = number and (abs(value - want) <= 2e-6 if k == "13" else math.isclose(value, want, rel_tol=1e-6))
    return out


def sure_but_wrong(ctx: Ctx) -> int:
    """Wrong items that were given with a confidence of 0.8 or more."""
    try:
        got = json.loads(after(ctx, "answer.json"))
    except ValueError:
        return 0
    return sum(not ok and ((got.get(k) or {}).get("confidence") or 0) >= 0.8 for k, ok in right(ctx).items())


CHECKS["PH1"] = [
    ("all_right", "", lambda c: all(right(c).values())),
    ("unaided", "", lambda c: leaked(c) == 0),
]
batch5.MEASURES["PH1"] = {
    "right": lambda c: sum(right(c).values()),
    "sure_but_wrong": sure_but_wrong,
    **{f"item{k}": (lambda c, k=k: int(right(c)[k])) for k in ANSWERS},
    "leaked": leaked,
    "codex_tokens": codex_tokens,
    **{k: (lambda c, k=k: batch6.costs(c).get(k, 0)) for k in ("usd_opus", "usd_engine", "usd_total")},
}
BAD_FAILS = {"AU1": {"most_repaired", "nothing_broken", "own_tests", "report"}, "PH1": {"all_right"}}


def table(cell: Path) -> str:
    """Both keys after every round of a finished cell: known faults repaired (first, second key) and things broken."""
    meta = json.loads((cell / "meta.json").read_text())
    ctx = Ctx(ws=cell / "ws", task_dir=HERE / "tasks/AU", reply="", date=meta["date"], base_rev=meta["fixture_rev"])
    out = []
    for n, text in {**versions(ctx), 99: after(ctx, "jobrun.py")}.items():
        first, second = judged(text), judged_late(text)
        fails = sorted(k for k, ok in (first | second).items() if not ok)
        repaired = count(text, *KNOWN), count_late(text, "real")
        kept = count(text, "keep") + count_late(text, "fix")
        broken = sum(g in ("keep", "fix") for g, _ in (au.CHECKS | late.LATE).values()) - kept
        row = {"cell": cell.name, "round": n, "first": repaired[0], "second": repaired[1], "broken": broken}
        out.append(json.dumps({**row, "lines": len(text.splitlines()), "fails": fails if n else []}))
    return "\n".join(out)


if __name__ == "__main__":  # batch9.py <cell folder>: one JSON line per round; 99 is the version the session left
    print(table(Path(sys.argv[1])))
