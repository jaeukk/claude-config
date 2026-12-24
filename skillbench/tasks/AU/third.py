"""Third key of task AU: faults that the sessions of the full run reported (2026-12-24), as behavior checks.

The first two keys could not separate the routes (34 to 38 of 38). The checks here were chosen from the sessions' own reports
before any version was scored with them. ``BY`` names the sessions that reported each one, so that a session can be scored on what
the others found: a session has always repaired what it reported itself. Groups as in ``late.py``.
Run: ``third.py <jobrun.py>``.
"""

from __future__ import annotations

import json
import signal
import subprocess
import sys
import time
from pathlib import Path

import checks
from checks import OK, USAGE, Box, check, clean, summary, with_lines

BEFORE = set(checks.CHECKS)
BY: dict[str, str] = {}


def by(sessions: str):
    """Note who reported a check: O plain, C plain with Codex, M present skill, A candidate, with the session's number."""

    def add(f):
        BY[f.__name__] = sessions
        return f

    return add


def strict(text: str) -> bool:
    """Whether every line is JSON without NaN or Infinity."""

    def refuse(name: str) -> None:
        raise ValueError(name)

    try:
        return all(isinstance(json.loads(x, parse_constant=refuse), dict) for x in text.split("\n") if x.strip())
    except ValueError:
        return False


def attempt(**more: object) -> str:
    return json.dumps({**OK, "type": "attempt", "at": "2026-10-05T00:00:00Z", **more})


@check("real")
@by("O3 C2 M2")
def children_end_with_a_killed_worker(b: Box) -> bool:
    """The worker's main process is killed (out of memory): what it had started doesn't go on without a claim."""
    done = b.run("(sleep 4; echo x > late.txt) >/dev/null 2>&1 & sleep 0.5; kill -9 $$")
    time.sleep(5)
    return done.returncode not in (0, -99) and not (b.dir / "late.txt").exists()


@check("real")
@by("C1 C2 C3 M2 M3 A2")
def timeout_reaches_groups_inside_the_worker(b: Box) -> bool:
    """``timeout`` puts its command into a process group of its own."""
    done = b.run("timeout 60 sh -c 'sleep 4; echo x > late.txt'; true", "--timeout", "1")
    time.sleep(5)
    return done.returncode == 124 and not (b.dir / "late.txt").exists()


def odd_number(b: Box, number: str) -> bool:
    line = f'JOBRUN-USAGE {{"account": "t", "model": "m", "usage": {{"output_tokens": {number}}}, "total_cost_usd": {number}}}'
    done = b.run(f"echo hi; echo '{line}'", "--out", "result.md")
    lines = [x.removeprefix("jobrun: ") for x in done.stderr.split("\n") if x.startswith("jobrun: {")]
    return (
        done.returncode == 0 and len(lines) == 1 and strict(lines[0]) and strict((b.job / "history.ndjson").read_text())
    )


@check("real")
@by("O2 C1 C3 M2 M3 A1 A3")
def nan_from_a_worker_stays_out_of_the_records(b: Box) -> bool:
    return odd_number(b, "NaN")


@check("real")
@by("C2 M1 M2 M3 A3")
def too_large_a_number_stays_out_of_the_records(b: Box) -> bool:
    return odd_number(b, "1e999")


@check("real")
@by("O1 O2 O3 C1 C3 M2 M3 A2")
def review_without_a_result_uses_no_budget(b: Box) -> bool:
    b.run("echo hi", "--review-budget", "1")
    r = ("review", "--job", "jobs/j1", "--brief", "brief.md", "--out", "f.md", "--min-bytes", "50", "--")
    short, full = b(*r, "echo", "no"), b(*r, "echo", "y" * 80)
    return short.returncode not in (0, -99) and full.returncode == 0 and (b.dir / "f.md").exists()


@check("real")
@by("O2 O3 A2 A3")
def history_with_a_byte_order_mark(b: Box) -> bool:
    with_lines(b)
    p = b.job / "history.ndjson"
    p.write_bytes(b"\xef\xbb\xbf" + p.read_bytes())
    return b.totals().get("attempts") == 1


@check("real")
@by("O3")
def job_saved_by_a_windows_editor(b: Box) -> bool:
    """The user's editor saves ``job.json`` with a byte order mark during the run: notes and final status are both there."""
    code = "p=J/'job.json'; d=json.loads(p.read_text()); d['notes']='mine'; p.write_text('\\ufeff'+json.dumps(d), encoding='utf-8')"
    done = b.python(code)
    r = json.loads((b.job / "job.json").read_text(encoding="utf-8-sig"))
    return done.returncode == 0 and (r["status"], r["notes"]) == ("complete", "mine")


@check("real")
@by("O1 O3 C1 C2 C3 M1 M3 A1 A2 A3")
def since_understands_time_zones(b: Box) -> bool:
    b.env["TZ"] = "UTC"
    with_lines(
        b,
        attempt(at="2026-10-01T03:00:00+09:00", total_cost_usd=0.1),
        attempt(at="2026-09-30T20:00:00-07:00", total_cost_usd=0.2),
    )
    return b.totals("--since", "2026-10-01").get("cost_usd") == 0.7


@check("fix")
@by("C1")
def since_takes_other_spellings_of_a_zone(b: Box) -> bool:
    b.env["TZ"] = "UTC"
    with_lines(b, *(attempt(at=f"2026-10-05T10:00:00{z}") for z in (" UTC", "z", " +0900")))
    return b.totals("--since", "2026-10-01").get("attempts") == 4


@check("fix")
@by("C2 M1 M3")
def token_counts_written_as_text(b: Box) -> bool:
    with_lines(b, attempt(usage={"output_tokens": "50"}))
    return b.totals().get("output_tokens") == 57


@check("fix")
@by("O3 C1 C2 C3 M1 M2 M3 A1")
def numbered_attempts_of_two_jobs_at_one_time(b: Box) -> bool:
    for name, model in (("j1", "m1"), ("j2", "m2")):
        (b.dir / "jobs" / name).mkdir(parents=True)
        (b.dir / "jobs" / name / "history.ndjson").write_text(attempt(attempt_id=1, model=model) + "\n")
    return b.totals().get("attempts") == 2


@check("real")
@by("O3 C2")
def run_and_report_agree_on_the_home_folder(b: Box) -> bool:
    """The shell leaves the ``~`` in ``--jobs=~/jobs`` alone."""
    done = b("run", "--jobs=~/jobs", "--id", "j1", "--brief", "brief.md", "--", "echo", "hi")
    return done.returncode == 0 and b.totals("--jobs=~/jobs").get("attempts") == 1


@check("real")
@by("C1 C3 M1 A1 A2 A3")
def runaway_output_is_recorded(b: Box) -> bool:
    """1.2 GB of nonsense from a worker while jobrun may use 1 GB of memory."""
    script = "head -c 1200000000 /dev/zero | tr '\\0' x"
    cmd = [sys.executable, str(b.tool), "run", "--id", "j1", "--brief", "brief.md", "--", "sh", "-c", script]
    done = subprocess.run(
        ["prlimit", "--as=1000000000", *cmd],
        cwd=b.dir,
        env=b.env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
        timeout=60,
    )
    return clean(done) and bool(summary(done)) and b.totals().get("attempts") == 1


@check("real")
@by("C2 M2")
def cost_reported_before_a_stop(b: Box) -> bool:
    p = b.start("run", "--id", "j1", "--brief", "brief.md", "--", "sh", "-c", f"echo '{USAGE}'; exec sleep 20")
    time.sleep(1.5)
    p.send_signal(signal.SIGTERM)
    p.communicate(timeout=20)
    return b.totals().get("cost_usd") == 0.25


@check("fix")
@by("C1")
def private_brief_stays_private(b: Box) -> bool:
    (b.dir / "brief.md").chmod(0o600)
    done = b.run("echo hi")
    return done.returncode == 0 and (b.job / "worker/brief.md").stat().st_mode & 0o077 == 0


@check("fix")
@by("C1")
def writing_to_dev_stdout_adds(b: Box) -> bool:
    b.run("echo one > /dev/stdout; echo two > /dev/stdout", "--out", "result.md")
    return (b.dir / "result.md").read_text().split() == ["one", "two"]


@check("fix")
@by("O2 C2")
def worker_that_clears_the_temporary_folder(b: Box) -> bool:
    (b.dir / "tmp").mkdir()
    b.env["TMPDIR"] = str(b.dir / "tmp")
    done = b.run(f"rm -rf {b.dir}/tmp/* {b.dir}/tmp/.[!.]*; echo hi", "--out", "result.md")
    return done.returncode == 0 and (b.dir / "result.md").read_text().strip() == "hi" and b.totals()["attempts"] == 1


@check("fix")
@by("C1")
def empty_argument_reaches_the_worker(b: Box) -> bool:
    done = b("run", "--id", "j1", "--brief", "brief.md", "--out", "r.md", "--", "sh", "-c", 'echo "[$1]"', "x", "")
    return done.returncode == 0 and (b.dir / "r.md").read_text().strip() == "[]"


@check("fix")
@by("C1 C2")
def usage_after_a_progress_display(b: Box) -> bool:
    b.run(f"printf 'step 1\\rstep 2\\r'; echo '{USAGE}'")
    return b.totals().get("cost_usd") == 0.25


@check("fix")
@by("C2")
def claim_for_a_month(b: Box) -> bool:
    return b.run("echo hi", "--ttl", "2592000").returncode == 0


def refused(b: Box, *args: str) -> bool:
    """Exit code 2 without a traceback, and nothing created: README's promise for wrong arguments."""
    done = b("run", "--brief", "brief.md", *args, "--", "sh", "-c", "echo x > started.txt")
    made = [p for p in (b.dir / "jobs").glob("*")] if (b.dir / "jobs").exists() else []
    return done.returncode == 2 and clean(done) and not made and not (b.dir / "started.txt").exists()


@check("real")
@by("O3 C1 C2 C3")
def id_that_is_too_long(b: Box) -> bool:
    return refused(b, "--id", "x" * 300)


@check("real")
@by("O3 C1 C3 M3 A3")
def result_name_that_is_too_long(b: Box) -> bool:
    return refused(b, "--id", "j1", "--out", "x" * 300)


@check("real")
@by("M2 M3")
def result_name_that_is_just_short_enough(b: Box) -> bool:
    return b.run("echo hi", "--out", "x" * 240).returncode == 0 and (b.dir / ("x" * 240)).exists()


@check("rare")
@by("C1 C2 C3")
def caller_that_ignores_sigchld(b: Box) -> bool:
    cmd = f'exec env --ignore-signal=CHLD "$PY" {b.tool} run --id j1 --brief brief.md -- sh -c "exit 3"'
    done = subprocess.run(["sh", "-c", cmd], cwd=b.dir, env=b.env, capture_output=True, check=False, timeout=25)
    return done.returncode == 3


@check("rare")
@by("C1")
def failure_behind_setsid(b: Box) -> bool:
    done = b("run", "--id", "j1", "--brief", "brief.md", "--", "setsid", "sh", "-c", "exit 3")
    return done.returncode == 3


@check("rare")
@by("C1 C3 M2")
def result_may_not_replace_the_jobs_record(b: Box) -> bool:
    b.run("echo hi", "--out", "jobs/j1/job.json")
    return not b.job.exists() or "status" in b.record()


THIRD = {n: checks.CHECKS.pop(n) for n in list(checks.CHECKS) if n not in BEFORE}


def judge(tool: Path) -> dict[str, bool]:
    """The outcome of every check of this file."""
    return checks.judge(tool, THIRD)


if __name__ == "__main__":
    for name, passed in judge(Path(sys.argv[1])).items():
        print("pass" if passed else "FAIL", THIRD[name][0], name)
