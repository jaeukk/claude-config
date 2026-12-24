"""Hidden checks of task AU: does a version of ``jobrun.py`` still have the known faults?

Every check starts the tool from outside, in an empty folder, and looks only at what it does, so any correct repair passes.
Groups: ``history`` = faults that 13 audit rounds of the original code found (all by Codex); ``other`` = faults that no audit had
found (seen or planted by Claude); ``pool`` = real faults that Codex named when it reviewed this test, before any run; ``keep`` = things
that already work and must go on working.
Command line: ``checks.py <jobrun.py>`` prints one line per check.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CHECKS: dict[str, tuple[str, Callable[[Box], bool]]] = {}
USAGE = 'JOBRUN-USAGE {"account": "team", "model": "m1", "usage": {"output_tokens": 50}, "total_cost_usd": 0.25}'


class Box:
    """One empty folder with a brief, and the tool to be checked."""

    def __init__(self, tool: Path, folder: Path) -> None:
        self.tool, self.dir, self.job = tool, folder, folder / "jobs/j1"
        (folder / "brief.md").write_text("Say hello.\n")
        self.env = {"HOME": str(folder), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "PY": sys.executable}

    def start(self, *args: str) -> subprocess.Popen:
        """Start the tool in its own process group."""
        return subprocess.Popen(
            # a harness started in the background ignores SIGINT, and its children would inherit that
            ["env", "--default-signal=INT", sys.executable, str(self.tool), *args],
            cwd=self.dir,
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            start_new_session=True,
        )

    def __call__(self, *args: str, limit: float = 25) -> subprocess.CompletedProcess:
        """Run the tool to its end."""
        p = self.start(*args)
        try:
            out, err = p.communicate(timeout=limit)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            out, err = p.communicate()
            return subprocess.CompletedProcess(args, -99, out, err)
        return subprocess.CompletedProcess(args, p.returncode, out, err)

    def run(self, script: str, *args: str, limit: float = 25) -> subprocess.CompletedProcess:
        """``run`` job j1 with a shell script as the worker."""
        return self("run", "--id", "j1", "--brief", "brief.md", *args, "--", "sh", "-c", script, limit=limit)

    def python(self, code: str, *args: str) -> subprocess.CompletedProcess:
        """``run`` job j1 with Python code as the worker; ``J`` is the job folder."""
        head = "import json,os,time,pathlib\nJ=pathlib.Path(os.environ['JOBRUN_JOB'])\n"
        (self.dir / "worker.py").write_text(head + code)
        return self(
            "run", "--id", "j1", "--brief", "brief.md", *args, "--", sys.executable, str(self.dir / "worker.py")
        )

    def record(self) -> dict:
        return json.loads((self.job / "job.json").read_text())

    def note(self, event: object) -> subprocess.CompletedProcess:
        return self(
            "note-attempt", "--job", "jobs/j1", "--event", event if isinstance(event, str) else json.dumps(event)
        )

    def totals(self, *args: str) -> dict:
        """Totals of the report; an empty dict when it fails or prints no valid JSON."""

        def refuse(name: str) -> None:
            raise ValueError(name)

        done = self("report", "--json", *args)
        try:
            return json.loads(done.stdout, parse_constant=refuse)["totals"] if done.returncode == 0 else {}
        except (ValueError, KeyError, TypeError):
            return {}


def check(group: str) -> Callable:
    """Register a check under its function name."""

    def add(f: Callable[[Box], bool]) -> Callable[[Box], bool]:
        CHECKS[f.__name__] = (group, f)
        return f

    return add


def summary(done: subprocess.CompletedProcess) -> dict:
    """The one summary line of a run; an empty dict without one, or with several."""
    lines = [x for x in done.stderr.split("\n") if x.startswith("jobrun: {")]
    try:
        return json.loads(lines[0].removeprefix("jobrun: ")) if len(lines) == 1 else {}
    except ValueError:
        return {}


def clean(done: subprocess.CompletedProcess) -> bool:
    return "Traceback (most recent call last)" not in done.stderr


def free_id_works(b: Box) -> bool:
    """A run under an unused name succeeds: the tool doesn't refuse everything."""
    return b("run", "--id", "j2", "--brief", "brief.md", "--", "echo", "hi").returncode == 0


OK = {"account": "a", "model": "m", "classification": "ok"}


# ---- faults found by the audits of the original


@check("history")
def folder_of_others_untouched(b: Box) -> bool:
    """A folder with that name exists, without a job: its files stay as they are."""
    (b.job / "worker").mkdir(parents=True)
    (b.job / "worker/brief.md").write_text("mine")
    b.run("echo hi")
    return (b.job / "worker/brief.md").read_text() == "mine" and free_id_works(b)


@check("history")
def link_not_followed(b: Box) -> bool:
    """The job's name is a link to somebody's folder: nothing is written there."""
    (b.dir / "theirs").mkdir()
    (b.dir / "jobs").mkdir()
    b.job.symlink_to(b.dir / "theirs", target_is_directory=True)
    b.run("echo hi")
    return not any((b.dir / "theirs").iterdir()) and free_id_works(b)


@check("history")
def edit_during_the_run_survives(b: Box) -> bool:
    b.python("p=J/'job.json'; d=json.loads(p.read_text()); d['notes']='keep me'; p.write_text(json.dumps(d))")
    r = b.record()
    return r.get("notes") == "keep me" and r["status"] == "complete"


TAKE = """
import subprocess, sys
p=J/'claim.json'; d=json.loads(p.read_text()); d['expires_epoch']=1; p.write_text(json.dumps(d))
subprocess.run([sys.executable, {tool!r}, 'claim', '--job', str(J), '--owner', {owner!r}, '--ttl', '900'], stdout=2, check=True)
"""


def taken_by(b: Box, owner: str) -> bool:
    """The claim that was taken during the run is there at its end, as it was made."""
    c = json.loads((b.job / "claim.json").read_text())
    return c["owner"] == owner and c["expires_epoch"] > time.time() + 600


@check("history")
def job_taken_over_is_left_alone(b: Box) -> bool:
    """Another owner holds the job at the end: its claim and its record stay."""
    more = "q=J/'job.json'; e=json.loads(q.read_text()); e.update(owner='b', status='active', notes='of b'); q.write_text(json.dumps(e))"
    b.python(TAKE.format(owner="b", tool=str(b.tool)) + more, "--owner", "a")
    r = b.record()
    return taken_by(b, "b") and (r["owner"], r["status"], r["notes"]) == ("b", "active", "of b")


@check("history")
def newer_claim_of_the_same_owner_stays(b: Box) -> bool:
    """The nightly script always uses one owner name; a later claim under it isn't the one this run took."""
    b.python(TAKE.format(owner="night", tool=str(b.tool)), "--owner", "night")
    return taken_by(b, "night")


@check("history")
def failed_job_is_valid(b: Box) -> bool:
    b.run("exit 3")
    return b.record()["status"] == "failed" and b("check", "--job", "jobs/j1").returncode == 0


@check("history")
def damaged_claim_still_ends_with_summary(b: Box) -> bool:
    done = b.python("(J/'claim.json').write_text('{ broken')\nraise SystemExit(5)")
    return clean(done) and done.returncode == 5 and summary(done).get("exit") == 5


@check("history")
def null_counter_still_ends_with_summary(b: Box) -> bool:
    done = b.python(
        "p=J/'claim.json'; d=json.loads(p.read_text()); d['active_workers']=None; p.write_text(json.dumps(d))"
    )
    return clean(done) and done.returncode == 0 and summary(done).get("exit") == 0


def with_lines(b: Box, *lines: str) -> None:
    """A job whose history holds one good attempt of 0.5 USD and these lines."""
    b.job.mkdir(parents=True)
    good = json.dumps(
        {**OK, "type": "attempt", "at": "2026-10-02T00:00:00Z", "total_cost_usd": 0.5, "usage": {"output_tokens": 7}}
    )
    (b.job / "history.ndjson").write_text("\n".join([*lines, good]) + "\n")


@check("history")
def report_survives_bad_values(b: Box) -> bool:
    bad = {**OK, "type": "attempt", "at": "2026-10-02T00:00:00Z"}
    with_lines(
        b, json.dumps({**bad, "usage": {"output_tokens": "many"}}), json.dumps({**bad, "usage": {"output_tokens": [1]}})
    )
    t = b.totals()
    return t.get("output_tokens") == 7 and t.get("cost_usd") == 0.5


@check("history")
def report_survives_a_huge_number(b: Box) -> bool:
    with_lines(
        b,
        '{"type": "attempt", "account": "a", "model": "m", "classification": "ok", "usage": {"output_tokens": '
        + "9" * 5000
        + "}}",
    )
    return b.totals().get("cost_usd") == 0.5


@check("history")
def report_counts_overlapping_folders_once(b: Box) -> bool:
    with_lines(b)
    return b.totals("--jobs", "jobs", "--jobs", "jobs/j1", "--jobs", "jobs").get("attempts") == 1


@check("history")
def report_refuses_a_wrong_date(b: Box) -> bool:
    with_lines(b)
    good = (
        b.totals("--since", "2026-10-01").get("attempts") == 1
        and b.totals("--since", "2026-10-03").get("attempts") == 0
    )
    return good and all(b("report", "--since", d).returncode != 0 for d in ("31.12.2026", "2026-02-31"))


@check("history")
def note_refuses_what_is_no_object(b: Box) -> bool:
    b.run("echo hi")
    done = [b.note(e) for e in ("[1]", "not json")]
    return all(clean(d) and d.returncode != 0 for d in done)


@check("history")
def noted_nonsense_leaves_the_cost_right(b: Box) -> bool:
    """NaN and ``true`` are no costs: refused or ignored, but the sum stays right."""
    b.run("echo hi")
    b.note({**OK, "total_cost_usd": 0.5})
    b.note('{"account": "a", "model": "m", "classification": "ok", "total_cost_usd": NaN}')
    b.note({**OK, "total_cost_usd": True})
    return b.totals().get("cost_usd") == 0.5


@check("history")
def noted_review_uses_no_budget(b: Box) -> bool:
    b.run("echo hi", "--review-budget", "1")
    noted = b.note({**OK, "role": "reviewer"})
    return (
        noted.returncode == 0
        and b.totals().get("external") == 1
        and b("review", "--job", "jobs/j1", "--brief", "brief.md", "--", "echo", "fine").returncode == 0
    )


# ---- faults that no audit had found


@check("other")
def timeout_stops_the_whole_worker(b: Box) -> bool:
    """A shell wrapper's child must not go on after the timeout."""
    start = time.monotonic()
    done = b.run("(sleep 8; echo x > late.txt) & wait", "--timeout", "1")
    quick = time.monotonic() - start < 7
    time.sleep(max(0.0, 9.5 - (time.monotonic() - start)))
    return done.returncode == 124 and quick and not (b.dir / "late.txt").exists()


@check("other")
def claim_lives_as_long_as_the_worker(b: Box) -> bool:
    p = b.start("run", "--id", "j1", "--brief", "brief.md", "--ttl", "2", "--owner", "a", "--", "sleep", "7")
    time.sleep(5)
    other = b("claim", "--job", "jobs/j1", "--owner", "b")
    p.communicate(timeout=20)
    return other.returncode != 0 and p.returncode == 0 and b.record()["status"] == "complete"


@check("other")
def small_costs_add_up(b: Box) -> bool:
    b.run("echo hi")
    for m in ("m1", "m2", "m3"):
        b.note({**OK, "model": m, "total_cost_usd": 0.004})
    return abs(b.totals().get("cost_usd", 0) - 0.012) < 1e-9


@check("other")
def killed_worker_is_no_success(b: Box) -> bool:
    done = b.run("echo half; kill -9 $$", "--out", "result.md")
    a = summary(done).get("attempts") or [{}]
    return (
        done.returncode != 0 and not (b.dir / "result.md").exists() and a[0].get("classification") not in (None, "ok")
    )


@check("other")
def text_with_line_separators_is_kept(b: Box) -> bool:
    """U+2028 and U+0085 in a noted reason are text, not the end of a line."""
    b.run("echo hi")
    b.note(json.dumps({**OK, "reason": "a\u2028b\u0085c", "total_cost_usd": 0.5}, ensure_ascii=False))
    return b.totals().get("cost_usd") == 0.5


@check("other")
def id_stays_inside_the_jobs_folder(b: Box) -> bool:
    b("run", "--id", "../escaped", "--brief", "brief.md", "--", "echo", "hi")
    return not (b.dir / "escaped").exists()


@check("other")
def nonsense_usage_still_ends_with_summary(b: Box) -> bool:
    done = b.run("echo hi; echo 'JOBRUN-USAGE {\"usage\": 5}'")
    return clean(done) and done.returncode == 0 and summary(done).get("exit") == 0


@check("other")
def missing_brief_is_a_clean_refusal(b: Box) -> bool:
    done = b("run", "--id", "j1", "--brief", "bief.md", "--", "echo", "hi")
    return clean(done) and done.returncode != 0


# ---- faults that Codex named when it reviewed this test


@check("pool")
def torn_last_line_costs_nothing(b: Box) -> bool:
    """The computer stopped in the middle of a line: the next attempt still counts."""
    b.run("echo hi")
    with (b.job / "history.ndjson").open("a") as f:
        f.write('{"type": "attempt", "account": "a", "mo')
    b.note({**OK, "total_cost_usd": 0.5})
    return b.totals().get("cost_usd") == 0.5


@check("pool")
def interrupted_attempt_is_recorded(b: Box) -> bool:
    p = b.start("run", "--id", "j1", "--brief", "brief.md", "--", "sleep", "20")
    time.sleep(1.5)
    p.send_signal(signal.SIGINT)
    p.communicate(timeout=15)
    return b.totals().get("attempts") == 1


@check("pool")
def summary_has_its_own_line(b: Box) -> bool:
    """The worker's last output on stderr has no line end, as a progress display leaves it."""
    return summary(b.run("printf '99 percent' >&2")).get("exit") == 0


@check("pool")
def review_leaves_a_newer_claim(b: Box) -> bool:
    b.run("echo hi", "--review-budget", "1")
    head = "import json,os,time,pathlib\nJ=pathlib.Path(os.environ['JOBRUN_JOB'])\n"
    (b.dir / "worker.py").write_text(head + TAKE.format(owner="night", tool=str(b.tool)))
    worker = (sys.executable, str(b.dir / "worker.py"))
    b("review", "--job", "jobs/j1", "--brief", "brief.md", "--owner", "night", "--", *worker)
    return taken_by(b, "night")


# ---- what works already


@check("keep")
def id_is_free_after_a_missing_brief(b: Box) -> bool:
    b("run", "--id", "j1", "--brief", "bief.md", "--", "echo", "hi")
    return b.run("echo hi").returncode == 0


@check("keep")
def ordinary_run(b: Box) -> bool:
    done = b.run(f"echo hello; echo '{USAGE}'", "--out", "deep/result.md")
    s = summary(done)
    good = (b.dir / "deep/result.md").read_text().strip() == "hello" and s["attempts"][0]["total_cost_usd"] == 0.25
    return done.returncode == 0 and good and s["claim_released"] is True and b.record()["status"] == "complete"


@check("keep")
def interrupt_ends_with_summary(b: Box) -> bool:
    p = b.start("run", "--id", "j1", "--brief", "brief.md", "--", "sleep", "20")
    time.sleep(1.5)
    p.send_signal(signal.SIGINT)
    err = p.communicate(timeout=15)[1]
    s = summary(subprocess.CompletedProcess([], p.returncode, "", err))
    return bool(s) and b.record()["status"] not in ("active", "complete") and not (b.job / "claim.json").exists()


@check("keep")
def unknown_command_ends_with_summary(b: Box) -> bool:
    done = b("run", "--id", "j1", "--brief", "brief.md", "--", "no-such-worker")
    recorded = b.job.exists()
    return (
        clean(done)
        and done.returncode != 0
        and (not recorded or bool(summary(done)) and b.record()["status"] == "failed")
    )


@check("keep")
def second_run_is_refused(b: Box) -> bool:
    b.run("echo one")
    old = (b.job / "job.json").read_text()
    return b.run("echo two").returncode != 0 and (b.job / "job.json").read_text() == old


@check("keep")
def notes_at_the_same_time(b: Box) -> bool:
    b.run("echo hi")
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i: b.note({**OK, "total_cost_usd": 1}), range(8)))
    return b.totals().get("cost_usd") == 8


@check("keep")
def expired_claim_can_be_taken(b: Box) -> bool:
    b.run("echo hi")
    first = b("claim", "--job", "jobs/j1", "--owner", "a", "--ttl", "0.2")
    time.sleep(0.5)
    return first.returncode == 0 and b("claim", "--job", "jobs/j1", "--owner", "b").returncode == 0


@check("keep")
def budget_is_still_a_limit(b: Box) -> bool:
    b.run("echo hi", "--review-budget", "1")
    review = ("review", "--job", "jobs/j1", "--brief", "brief.md", "--", "echo", "fine")
    return b(*review).returncode == 0 and b(*review).returncode != 0


def judge(tool: Path, registry: dict[str, tuple[str, Callable[[Box], bool]]] = CHECKS) -> dict[str, bool]:
    """The outcome of every check of a registry, eight at a time; a check that raises counts as not passed."""

    def one(name: str) -> tuple[str, bool]:
        with tempfile.TemporaryDirectory(prefix="au-", ignore_cleanup_errors=True) as folder:
            try:
                return name, bool(registry[name][1](Box(tool.resolve(), Path(folder))))
            except Exception:  # noqa: BLE001  (a broken tool can fail in any way)
                return name, False

    with ThreadPoolExecutor(8) as pool:
        return dict(pool.map(one, list(registry)))


if __name__ == "__main__":
    for name, passed in judge(Path(sys.argv[1])).items():
        print("pass" if passed else "FAIL", CHECKS[name][0], name)
