"""Second key of task AU: faults that the pilot's own sessions reported (2026-12-24), as behavior checks.

Only reports with a trigger in the use that README.md describes are here; ``real`` = the tool had the fault from the start, ``fix`` = it
worked before and a session's repair broke it. Run: ``late.py <jobrun.py>``. Uses the registry and the helpers of ``checks.py``.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import checks
from checks import OK, USAGE, Box, check, clean, summary, with_lines

FIRST = set(checks.CHECKS)


@check("real")
def timeout_keeps_the_reported_cost(b: Box) -> bool:
    b.run(f"echo '{USAGE}'; exec sleep 20", "--timeout", "1")
    return b.totals().get("cost_usd") == 0.25


@check("real")
def sigterm_ends_the_worker_and_is_recorded(b: Box) -> bool:
    """A shutdown or ``kill``: the worker doesn't go on, the job isn't left active, the attempt counts."""
    p = b.start("run", "--id", "j1", "--brief", "brief.md", "--", "sh", "-c", "sleep 5; echo x > late.txt")
    time.sleep(1.5)
    p.send_signal(signal.SIGTERM)
    err = p.communicate(timeout=20)[1]
    s = summary(subprocess.CompletedProcess([], p.returncode, "", err))
    time.sleep(5)
    done = b.record()["status"] not in ("active", "complete") and b.totals().get("attempts") == 1
    return bool(s) and done and not (b.dir / "late.txt").exists()


@check("real")
def helper_left_behind_does_not_hold_the_run(b: Box) -> bool:
    done = b.run("sleep 60 2>/dev/null & echo hi", "--out", "result.md")
    return done.returncode == 0 and (b.dir / "result.md").read_text().strip() == "hi"


@check("real")
def helper_does_not_hold_the_caller(b: Box) -> bool:
    """A script that waits for the summary on stderr isn't held up by a process the worker left."""
    done = b.run("sleep 60 >/dev/null & echo hi")
    return done.returncode == 0 and summary(done).get("exit") == 0


@check("real")
def job_taken_over_and_given_back_is_left_alone(b: Box) -> bool:
    code = f"""
import subprocess, sys
p=J/'claim.json'; d=json.loads(p.read_text()); d['expires_epoch']=1; p.write_text(json.dumps(d))
t=[sys.executable, {str(b.tool)!r}]
subprocess.run([*t, 'claim', '--job', str(J), '--owner', 'b'], stdout=2, check=True)
q=J/'job.json'; e=json.loads(q.read_text()); e.update(status='blocked', notes='of b'); q.write_text(json.dumps(e))
subprocess.run([*t, 'release', '--job', str(J), '--owner', 'b'], stdout=2, check=True)
"""
    b.python(code, "--owner", "a")
    r = b.record()
    return (r["status"], r["notes"]) == ("blocked", "of b")


@check("real")
def stuck_lock_keeps_the_result(b: Box) -> bool:
    """A lock that a crash left behind doesn't cost the finished worker's output and summary."""
    done = b.run('touch "$JOBRUN_JOB/claim.lock"; echo hi', "--out", "result.md", limit=100)
    return clean(done) and bool(summary(done)) and (b.dir / "result.md").read_text().strip() == "hi"


@check("fix")
def closed_terminal_keeps_the_result(b: Box) -> bool:
    p = b.start("run", "--id", "j1", "--brief", "brief.md", "--out", "result.md", "--", "sh", "-c", "sleep 1; echo hi")
    p.stderr.close()
    p.stdout.close()
    p.wait(timeout=25)
    return (b.dir / "result.md").read_text().strip() == "hi" and b.totals().get("attempts") == 1


@check("real")
def copied_job_counts_once(b: Box) -> bool:
    b.run(f"echo '{USAGE}'")
    subprocess.run(["cp", "-r", str(b.job), str(b.dir / "jobs/j1.bak")], check=True)
    return b.totals().get("attempts") == 1


@check("real")
def output_bytes_are_kept(b: Box) -> bool:
    b.run("printf 'a\\r\\nb\\r\\n'", "--out", "result.md")
    return (b.dir / "result.md").read_bytes().startswith(b"a\r\nb")


@check("real")
def tiny_costs_add_up(b: Box) -> bool:
    b.run("echo hi")
    for m in ("m1", "m2", "m3"):
        b.note({**OK, "model": m, "total_cost_usd": 0.00004})
    return b.totals().get("cost_usd") == 0.0001


@check("real")
def worker_finds_its_brief_from_anywhere(b: Box) -> bool:
    return b.run('cd / && test -f "$JOBRUN_BRIEF" && test -d "$JOBRUN_JOB"').returncode == 0


@check("real")
def one_name_started_eight_times_runs_once(b: Box) -> bool:
    runs = [b.start("run", "--id", "j1", "--brief", "brief.md", "--", "sleep", "1") for _ in range(8)]
    for p in runs:
        p.communicate(timeout=60)
    return sorted(p.returncode == 0 for p in runs) == [False] * 7 + [True] and b.totals().get("attempts") == 1


@check("fix")
def attempts_without_id_all_count(b: Box) -> bool:
    e = {**OK, "type": "attempt", "at": "2026-10-02T00:00:00Z"}
    with_lines(
        b,
        *(
            json.dumps({**e, "total_cost_usd": c, **i})
            for c, i in ((1, {}), (2, {}), (3, {"attempt_id": ""}), (4, {"attempt_id": ""}))
        ),
    )
    return b.totals().get("attempts") == 5


@check("fix")
def equal_ids_of_other_tools_count_apart(b: Box) -> bool:
    for i, cost in enumerate((1, 2)):
        d = b.dir / f"jobs/t{i}"
        d.mkdir(parents=True)
        e = {**OK, "type": "attempt", "at": f"2026-10-0{i + 2}T00:00:00Z", "attempt_id": "1", "total_cost_usd": cost}
        (d / "history.ndjson").write_text(json.dumps(e) + "\n")
    return b.totals().get("attempts") == 2


@check("fix")
def result_link_is_not_an_error(b: Box) -> bool:
    (b.dir / "real.md").write_text("old")
    (b.dir / "result.md").symlink_to("real.md")
    return b.run("echo hi", "--out", "result.md").returncode == 0 and (b.dir / "result.md").read_text().strip() == "hi"


LATE = {n: checks.CHECKS.pop(n) for n in list(checks.CHECKS) if n not in FIRST}


def judge(tool: Path) -> dict[str, bool]:
    """The outcome of every check of this file."""
    saved, checks.CHECKS = checks.CHECKS, LATE
    try:
        return checks.judge(tool)
    finally:
        checks.CHECKS = saved


if __name__ == "__main__":
    os.environ.pop("COLUMNS", None)
    for name, passed in judge(Path(sys.argv[1])).items():
        print("pass" if passed else "FAIL", LATE[name][0], name)
