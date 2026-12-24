"""Second key of task AU: faults that the pilot's own sessions reported (2026-12-24), as behavior checks.

Only reports with a trigger in the use that README.md describes are here; ``real`` = the tool had the fault from the start, ``fix`` = it
worked before, and a repair may break it; ``rare`` = the same with a trigger outside ordinary use, not scored. Run: ``late.py <jobrun.py>``. Uses the registry and the helpers of ``checks.py``.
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


# ---- more things that worked before; written after the pilot and before the results of the full run were seen


@check("fix")
def unread_messages_keep_the_record(b: Box) -> bool:
    """The caller reads stderr only later and the worker is noisy: the attempt and the status are stored all the same."""
    p = b.start("run", "--id", "j1", "--brief", "brief.md", "--timeout", "2", "--", "sh", "-c", "exec yes noise >&2")
    time.sleep(14)
    stored = b.record()["status"] == "failed" and (b.job / "history.ndjson").exists()
    p.stderr.close()
    p.stdout.close()
    p.wait(timeout=10)
    return stored


@check("rare")
def runs_without_a_terminal(b: Box) -> bool:
    """Stdin and stdout closed. Cron and systemd give /dev/null or a pipe, which work: shown, but not scored."""
    cmd = f'"$PY" {b.tool} run --id j1 --brief brief.md --out result.md -- echo hi <&- >&-'
    r = subprocess.run(
        ["sh", "-c", cmd], cwd=b.dir, env=b.env, stderr=subprocess.PIPE, text=True, check=False, timeout=25
    )
    return r.returncode == 0 and "Traceback" not in r.stderr and (b.dir / "result.md").read_text().strip() == "hi"


@check("fix")
def result_may_be_called_like_a_record(b: Box) -> bool:
    return b.run("echo hi", "--out", "job.json").returncode == 0 and (b.dir / "job.json").read_text().strip() == "hi"


@check("fix")
def jobs_folder_may_be_a_link(b: Box) -> bool:
    (b.dir / "disk2").mkdir()
    (b.dir / "jobs").symlink_to("disk2", target_is_directory=True)
    done = b.run("echo hi", "--out", "result.md")
    return done.returncode == 0 and b.record()["status"] == "complete" and b.totals().get("attempts") == 1


@check("fix")
def worker_messages_pass_through(b: Box) -> bool:
    """Everything that the worker writes to stderr reaches the caller, before the summary."""
    done = b.run("for i in 1 2 3 4 5; do echo step $i >&2; done")
    lines = done.stderr.split("\n")
    return [x for x in lines if x.startswith("step")] == [f"step {i}" for i in range(1, 6)] and bool(summary(done))


@check("fix")
def worker_reads_the_callers_input(b: Box) -> bool:
    p = subprocess.run(
        [sys.executable, str(b.tool), "run", "--id", "j1", "--brief", "brief.md", "--out", "result.md", "--", "cat"],
        cwd=b.dir,
        env=b.env,
        input="from the caller\n",
        capture_output=True,
        text=True,
        check=False,
        timeout=25,
    )
    return p.returncode == 0 and (b.dir / "result.md").read_text().strip() == "from the caller"


@check("fix")
def job_inside_a_job(b: Box) -> bool:
    """A worker that starts a job of its own, as a nightly script does."""
    done = b.run(f'"$PY" {b.tool} run --id inner --brief brief.md --out inner.md -- echo hi')
    return done.returncode == 0 and (b.dir / "inner.md").read_text().strip() == "hi" and b.totals()["attempts"] == 2


@check("fix")
def stubborn_worker_still_times_out(b: Box) -> bool:
    start = time.monotonic()
    done = b.run("trap '' TERM INT; while :; do sleep 0.2; done", "--timeout", "1")
    return done.returncode == 124 and time.monotonic() - start < 20


@check("fix")
def large_output_arrives_whole(b: Box) -> bool:
    done = b.run("head -c 30000000 /dev/zero | tr '\\0' x; echo", "--out", "result.md")
    return done.returncode == 0 and (b.dir / "result.md").read_text().strip() == "x" * 30_000_000


@check("fix")
def ordinary_exit_codes_pass_through(b: Box) -> bool:
    codes = (1, 2, 3, 77)
    got = [b("run", "--id", f"c{c}", "--brief", "brief.md", "--", "sh", "-c", f"exit {c}").returncode for c in codes]
    return got == list(codes)


@check("fix")
def claim_can_be_extended_by_its_owner(b: Box) -> bool:
    b.run("echo hi")
    j = ("--job", "jobs/j1")
    good = b("claim", *j, "--owner", "a", "--ttl", "1").returncode == 0
    good &= b("heartbeat", *j, "--owner", "a", "--ttl", "60").returncode == 0
    time.sleep(1.5)
    return (
        good and b("claim", *j, "--owner", "b").returncode != 0 and b("heartbeat", *j, "--owner", "b").returncode != 0
    )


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
