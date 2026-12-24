#!/usr/bin/env python3
"""jobrun: run one worker command as a recorded job. See README.md for the rules it keeps."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

STATUSES = ("pending", "active", "complete", "failed", "blocked")
ROLES = ("producer", "reviewer")
HEARTBEAT_SECONDS = 60.0
ATTEMPT_REQUIRED = ("account", "model", "classification")
JOB_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def _number(value: Any) -> float | None:
    """The value when it is a finite number of 0 or more; ``None`` for anything else."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return value if math.isfinite(value) and value >= 0 else None
    except OverflowError:
        return None


def _load(path: Path) -> dict[str, Any]:
    """A JSON object from a file; an empty one when the file is missing or damaged."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _replace(path: Path, text: str) -> None:
    """Replace a file in one step, through a new file under a name that nobody else uses."""
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}")
    with temporary.open("x", encoding="utf-8") as stream:
        stream.write(text)
    os.replace(temporary, path)


@dataclass(slots=True)
class Result:
    """Whether an operation was done, why, and its data."""

    ok: bool
    reason: str
    data: dict[str, Any] = field(default_factory=dict)

    def show(self) -> str:
        """The result as indented JSON."""
        return json.dumps({"ok": self.ok, "reason": self.reason, **self.data}, indent=2, ensure_ascii=False)


def utc_now() -> str:
    """The present time in UTC, ISO 8601 with microseconds."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def validate_job(job: Any) -> list[str]:
    """The faults of a job record; an empty list when it is valid."""
    if not isinstance(job, dict):
        return ["the job is not an object"]
    errors = [
        f"{key} is missing" for key in ("job_id", "status", "owner", "role", "command", "created_at") if key not in job
    ]
    if job.get("status") not in STATUSES:
        errors.append(f"status {job.get('status')!r} is not one of {', '.join(STATUSES)}")
    if job.get("role") not in ROLES:
        errors.append(f"role {job.get('role')!r} is not one of {', '.join(ROLES)}")
    if not isinstance(job.get("review_budget", 0), int) or job.get("review_budget", 0) < 0:
        errors.append("review_budget is not a whole number of 0 or more")
    return errors


# ---- the claim: who may work on a job now


@contextmanager
def _claim_lock(job_dir: Path, timeout: float = 10.0) -> Iterator[None]:
    """Hold the exclusive lock over one job's claim and records.

    A lock that stays is not stolen on a timer: its holder may only be suspended. The lock is held for a brief update, so
    a timeout means a crash, and the message says what to do.
    """
    lock = job_dir / "claim.lock"
    deadline = time.monotonic() + timeout
    while True:
        try:
            os.close(os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL))
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"{lock} is still held after {timeout} s; check that no jobrun works on it, then remove it"
                ) from None
            time.sleep(0.05)
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def _write_claim(path: Path, claim: dict[str, Any]) -> None:
    """Replace a claim file in one step, so that a reader sees the old or the new one."""
    _replace(path, json.dumps(claim, indent=2) + "\n")


def _change_claim(job_dir: Path, change: Callable[[dict[str, Any]], Result]) -> Result:
    """Apply ``change`` to the claim under the lock and store it when it was accepted."""
    path = job_dir / "claim.json"
    try:
        with _claim_lock(job_dir):
            if not path.exists():
                return Result(False, "the job has no claim")
            claim = _load(path)
            result = change(claim)
            if result.ok:
                _write_claim(path, claim)
            return result
    except OSError as error:
        return Result(False, str(error))


def _no_job(job_dir: Path) -> Result | None:
    """A refusal when the folder holds no job; ``None`` when it does."""
    if not (job_dir / "job.json").is_file():
        return Result(False, f"{job_dir} holds no job.json")
    return None


def acquire_claim(job_dir: Path, owner: str, ttl: float = 300.0) -> Result:
    """Take the job's claim for ``ttl`` seconds; only an expired claim is replaced."""
    missing = _no_job(job_dir)
    if missing is not None:
        return missing
    path = job_dir / "claim.json"
    try:
        with _claim_lock(job_dir):
            now = time.time()
            if path.exists():
                held = _load(path)
                if (_number(held.get("expires_epoch")) or 0) > now:
                    return Result(False, f"the job is claimed by {held.get('owner', 'unknown')}")
                path.replace(job_dir / f"claim.stale.{int(now)}.json")
            claim = {"owner": owner, "acquired_at": utc_now(), "expires_epoch": now + ttl, "active_workers": 0}
            _write_claim(path, claim)
            return Result(True, "claimed", {"claim": claim})
    except OSError as error:
        return Result(False, str(error))


def heartbeat(job_dir: Path, owner: str, ttl: float = 300.0, generation: str | None = None) -> Result:
    """Extend the owner's claim. ``generation`` (its ``acquired_at``) keeps an old renewer from extending a newer claim."""

    def change(claim: dict[str, Any]) -> Result:
        if claim.get("owner") != owner:
            return Result(False, "the claim has another owner")
        if generation is not None and claim.get("acquired_at") != generation:
            return Result(False, "the claim was taken again since")
        claim["expires_epoch"] = max(_number(claim.get("expires_epoch")) or 0, time.time() + ttl)
        return Result(True, "extended", {"expires_epoch": claim["expires_epoch"]})

    return _change_claim(job_dir, change)


def _count_worker(job_dir: Path, owner: str, step: int, generation: str | None = None) -> Result:
    """Count a worker in (+1) or out (-1) on the owner's claim."""

    def change(claim: dict[str, Any]) -> Result:
        if claim.get("owner") != owner:
            return Result(False, "the claim has another owner")
        if generation is not None and claim.get("acquired_at") != generation:
            return Result(False, "the claim was taken again since")
        if step > 0 and (_number(claim.get("expires_epoch")) or 0) <= time.time():
            return Result(False, "the claim has expired")
        claim["active_workers"] = max(0, int(_number(claim.get("active_workers")) or 0) + step)
        return Result(True, "counted", {"generation": claim.get("acquired_at")})

    return _change_claim(job_dir, change)


def release_claim(job_dir: Path, owner: str) -> Result:
    """Give the claim back; refused while one of its workers still runs."""
    path = job_dir / "claim.json"
    try:
        with _claim_lock(job_dir):
            if not path.exists():
                return Result(False, "the job has no claim")
            claim = _load(path)
            if claim.get("owner") != owner:
                return Result(False, "the claim has another owner")
            if _number(claim.get("active_workers")):
                return Result(False, "a worker is still counted")
            path.unlink()
            return Result(True, "released")
    except OSError as error:
        return Result(False, str(error))


# ---- the history: one JSON object per line


def _append_history(job_dir: Path, event: dict[str, Any]) -> None:
    """Add one event under the lock."""
    with _claim_lock(job_dir):
        path = job_dir / "history.ndjson"
        torn = path.exists() and path.read_bytes()[-1:] not in (b"", b"\n")  # a line cut off when the computer stopped
        with path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write("\n" * torn + json.dumps(event, ensure_ascii=False) + "\n")


def _read_history(path: Path) -> list[dict[str, Any]]:
    """The events of one history file, without unreadable lines."""
    if not path.exists():
        return []
    events = []
    for line in path.read_text(encoding="utf-8", errors="replace").split("\n"):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def reviews_done(job_dir: Path) -> int:
    """How many reviews of this job were completed."""
    return sum(
        event.get("type") == "attempt"
        and event.get("role") == "reviewer"
        and event.get("classification") == "ok"
        and event.get("source") != "external"
        for event in _read_history(job_dir / "history.ndjson")
    )


def note_attempt(job_dir: Path, fields: dict[str, Any]) -> Result:
    """Record an attempt that jobrun did not start, for the cost report. Needs no claim."""
    missing = _no_job(job_dir)
    if missing is not None:
        return missing
    if not isinstance(fields, dict):
        return Result(False, "the event is not an object")
    absent = [key for key in ATTEMPT_REQUIRED if not (isinstance(fields.get(key), str) and fields[key])]
    if absent:
        return Result(False, f"note-attempt needs text for {', '.join(absent)}")
    usage = fields.get("usage")
    tokens = usage.get("output_tokens") if isinstance(usage, dict) else None
    wrong = [
        n
        for n, v in (("total_cost_usd", fields.get("total_cost_usd")), ("output_tokens", tokens))
        if v is not None and _number(v) is None
    ]
    if wrong or not isinstance(usage, (dict, type(None))):
        return Result(False, f"not a number of 0 or more: {', '.join(wrong) or 'usage'}")
    event = {**fields, "at": utc_now(), "type": "attempt", "source": "external", "attempt_id": uuid.uuid4().hex}
    try:
        _append_history(job_dir, event)
    except (OSError, ValueError, TimeoutError) as error:
        return Result(False, f"not recorded: {error}")
    return Result(True, "recorded", {"attempt_id": event["attempt_id"]})


# ---- running a worker


def _usage_of(text: str) -> dict[str, Any]:
    """What the worker reported on its last ``JOBRUN-USAGE {...}`` line."""
    for line in reversed(text.split("\n")):
        if line.startswith("JOBRUN-USAGE "):
            try:
                usage = json.loads(line.removeprefix("JOBRUN-USAGE "))
            except ValueError:
                return {}
            if not isinstance(usage, dict):
                return {}
            usage["usage"] = usage["usage"] if isinstance(usage.get("usage"), dict) else None
            usage["total_cost_usd"] = _number(usage.get("total_cost_usd"))
            return usage
    return {}


def _publish(out: Path, text: str) -> None:
    """Write the result file in one step."""
    out.parent.mkdir(parents=True, exist_ok=True)
    _replace(out, text)


def dispatch(
    job_dir: Path,
    job: dict[str, Any],
    role: str,
    brief: Path,
    command: list[str],
    owner: str,
    *,
    ttl: float,
    timeout: float | None,
    out: Path | None,
    min_bytes: int,
) -> int:
    """Run the worker under the owner's claim, record the attempt, publish its output; return its exit code."""
    slot = _count_worker(job_dir, owner, +1)
    if not slot.ok:
        print(slot.show(), file=sys.stderr)
        return 2
    generation = slot.data["generation"]
    stop = threading.Event()

    def renew() -> None:
        while not stop.wait(min(HEARTBEAT_SECONDS, ttl / 4)):
            heartbeat(job_dir, owner, ttl, generation)

    renewer = threading.Thread(target=renew, daemon=True)
    renewer.start()
    environment = {**os.environ, "JOBRUN_JOB": str(job_dir), "JOBRUN_BRIEF": str(brief)}
    started, text, code, outcome = time.monotonic(), "", 2, "error"
    worker = None
    try:
        worker = subprocess.Popen(
            command,
            env=environment,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
        )
        text, _ = worker.communicate(timeout=timeout)
        code = worker.returncode if worker.returncode >= 0 else 128 - worker.returncode
        outcome = "error" if code else "ok"
    except subprocess.TimeoutExpired:
        code, outcome = 124, "timeout"
    except OSError as error:
        print(f"the worker did not start: {error}", file=sys.stderr)
        code = 127
    finally:
        if worker is not None and worker.returncode is None:
            os.killpg(worker.pid, signal.SIGKILL)
            worker.communicate()
        stop.set()
        renewer.join()
        _count_worker(job_dir, owner, -1, generation)
        usage = _usage_of(text)
        _append_history(
            job_dir,
            {
                "at": utc_now(),
                "type": "attempt",
                "source": "jobrun",
                "attempt_id": uuid.uuid4().hex,
                "role": role,
                "account": usage.get("account") or "local",
                "model": usage.get("model") or Path(command[0]).name,
                "classification": outcome,
                "exit": code,
                "seconds": round(time.monotonic() - started, 1),
                "usage": usage.get("usage"),
                "total_cost_usd": usage.get("total_cost_usd"),
            },
        )
    body = "\n".join(line for line in text.split("\n") if not line.startswith("JOBRUN-USAGE "))
    if out is not None and outcome == "ok":
        if len(body.encode()) < min_bytes:
            print(f"the output has fewer than {min_bytes} bytes; not published", file=sys.stderr)
            return code or 3
        _publish(out, body)
    return code


def _finish(job_dir: Path, owner: str, generation: str, status: str | None) -> Result:
    """Set the job's status, when one is given, and give the claim back; only while the claim is still the one that was taken."""
    try:
        with _claim_lock(job_dir):
            claim = _load(job_dir / "claim.json")
            if (claim.get("owner"), claim.get("acquired_at")) != (owner, generation):
                return Result(False, "the claim is not this run's any more; the job was left as it is")
            job = _load(job_dir / "job.json")
            if status and job:
                job.update(status=status, updated_at=utc_now())
                _replace(job_dir / "job.json", json.dumps(job, indent=2) + "\n")
            (job_dir / "claim.json").unlink()
            return Result(True, "released")
    except OSError as error:
        return Result(False, str(error))


def run_job(
    jobs: Path,
    brief: Path,
    command: list[str],
    *,
    job_id: str | None = None,
    owner: str,
    out: Path | None = None,
    ttl: float = 300.0,
    timeout: float | None = None,
    min_bytes: int = 1,
    review_budget: int = 0,
) -> int:
    """Run one worker with a record, in one call: job folder, claim, worker, release, summary."""
    if job_id is None:
        slug = re.sub(r"[^a-z0-9]+", "-", (out or brief).stem.lower()).strip("-")[:24] or "job"
        job_id = f"{datetime.now():%Y-%m-%d}-{slug}-{uuid.uuid4().hex[:6]}"
    elif not JOB_ID.fullmatch(job_id):
        print(Result(False, f"{job_id!r} is no name for a job folder").show(), file=sys.stderr)
        return 2
    now = utc_now()
    job: dict[str, Any] = {
        "job_id": job_id,
        "status": "active",
        "owner": owner,
        "role": "producer",
        "command": command,
        "review_budget": review_budget,
        "created_at": now,
        "updated_at": now,
        "notes": "",
    }
    errors = validate_job(job)
    if errors:
        print(Result(False, "the job is not valid", {"errors": errors}).show(), file=sys.stderr)
        return 2
    job_dir = jobs / job_id
    job_path = job_dir / "job.json"
    brief_copy = job_dir / "worker" / "brief.md"
    try:
        content = brief.read_bytes()
        jobs.mkdir(parents=True, exist_ok=True)
        job_dir.mkdir()
        brief_copy.parent.mkdir()
        brief_copy.write_bytes(content)
        _replace(job_path, json.dumps(job, indent=2) + "\n")
    except OSError as error:
        print(Result(False, f"no new job: {error}").show(), file=sys.stderr)
        return 2
    claim = acquire_claim(job_dir, owner, ttl)
    if not claim.ok:
        print(claim.show(), file=sys.stderr)
        return 2
    code = 2
    try:
        code = dispatch(
            job_dir, job, "producer", brief_copy, command, owner, ttl=ttl, timeout=timeout, out=out, min_bytes=min_bytes
        )
    finally:
        released = _finish(job_dir, owner, claim.data["claim"]["acquired_at"], "complete" if code == 0 else "failed")
        attempts = [
            {key: event.get(key) for key in ("account", "model", "classification", "total_cost_usd")}
            | {"output_tokens": event["usage"].get("output_tokens") if isinstance(event.get("usage"), dict) else None}
            for event in _read_history(job_dir / "history.ndjson")
            if event.get("type") == "attempt"
        ]
        print(
            "\njobrun: "
            + json.dumps(
                {
                    "job": str(job_dir),
                    "exit": code,
                    "status": _load(job_path).get("status"),
                    "claim_released": released.ok,
                    "attempts": attempts,
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
    return code


def review_job(
    job_dir: Path,
    brief: Path,
    command: list[str],
    *,
    owner: str,
    out: Path | None,
    ttl: float,
    timeout: float | None,
    min_bytes: int,
) -> int:
    """Run one reviewer on an existing job, within the job's review budget."""
    missing = _no_job(job_dir)
    if missing is not None:
        print(missing.show(), file=sys.stderr)
        return 2
    job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    done, budget = reviews_done(job_dir), int(job.get("review_budget", 0))
    if done >= budget:
        print(Result(False, f"the review budget is used up ({done} of {budget})").show(), file=sys.stderr)
        return 2
    claim = acquire_claim(job_dir, owner, ttl)
    if not claim.ok:
        print(claim.show(), file=sys.stderr)
        return 2
    try:
        return dispatch(
            job_dir, job, "reviewer", brief, command, owner, ttl=ttl, timeout=timeout, out=out, min_bytes=min_bytes
        )
    finally:
        _finish(job_dir, owner, claim.data["claim"]["acquired_at"], None)


# ---- the report


def report(roots: list[Path], since: str | None = None) -> dict[str, Any]:
    """Sum the attempts under ``roots`` by account and model. Attempts without a cost are counted, never estimated."""
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    found = sorted({history.resolve() for root in roots for history in root.expanduser().glob("**/history.ndjson")})
    for history in found:
        for event in _read_history(history):
            if event.get("type") != "attempt" or (since and str(event.get("at", "")) < since):
                continue
            key = (str(event.get("account") or "?"), str(event.get("model") or "?"))
            row = groups.setdefault(
                key,
                {
                    "account": key[0],
                    "model": key[1],
                    "attempts": 0,
                    "outcomes": {},
                    "output_tokens": 0,
                    "cost_usd": 0.0,
                    "uncosted": 0,
                    "external": 0,
                    "jobs": set(),
                },
            )
            row["attempts"] += 1
            outcome = str(event.get("classification") or "?")
            row["outcomes"][outcome] = row["outcomes"].get(outcome, 0) + 1
            usage = event.get("usage") if isinstance(event.get("usage"), dict) else {}
            row["output_tokens"] += int(_number(usage.get("output_tokens")) or 0)
            if _number(event.get("total_cost_usd")) is not None:
                row["cost_usd"] += float(event["total_cost_usd"])
            else:
                row["uncosted"] += 1
            row["external"] += event.get("source") == "external"
            row["jobs"].add(str(history.parent))
    rows = sorted(groups.values(), key=lambda row: (row["account"], -row["attempts"]))
    total = sum(row["cost_usd"] for row in rows)
    for row in rows:
        row["jobs"] = len(row["jobs"])
        row["cost_usd"] = round(row["cost_usd"], 4)
    totals = {key: sum(row[key] for row in rows) for key in ("attempts", "output_tokens", "uncosted", "external")}
    totals["cost_usd"] = round(total, 4)
    return {"files": len(found), "rows": rows, "totals": totals}


def print_report(result: dict[str, Any]) -> None:
    """Print a report as a table."""
    print(
        f"{'account':10} {'model':24} {'attempts':>8} {'out_tokens':>11} {'cost_usd':>9} {'uncosted':>8} {'jobs':>5}  outcomes"
    )
    for row in result["rows"]:
        outcomes = ", ".join(f"{name}={count}" for name, count in sorted(row["outcomes"].items()))
        print(
            f"{row['account']:10} {row['model'][:24]:24} {row['attempts']:>8} {row['output_tokens']:>11} "
            f"{row['cost_usd']:>9.2f} {row['uncosted']:>8} {row['jobs']:>5}  {outcomes}"
        )
    totals = result["totals"]
    print(
        f"{'total':35} {totals['attempts']:>8} {totals['output_tokens']:>11} {totals['cost_usd']:>9.2f} {totals['uncosted']:>8}"
        f"        ({result['files']} history files)"
    )


def _day(text: str) -> str:
    """A calendar date, YYYY-MM-DD."""
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", text):
        raise argparse.ArgumentTypeError(f"{text!r} is not a date YYYY-MM-DD")
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from None
    return text


def _parser() -> argparse.ArgumentParser:
    """The command line."""
    parser = argparse.ArgumentParser(prog="jobrun", description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="action", required=True)
    for name, text in (("run", "run a worker as a new job"), ("review", "run a reviewer on an existing job")):
        sub = commands.add_parser(name, help=text, allow_abbrev=False)
        if name == "run":
            sub.add_argument("--jobs", type=Path, default=Path("jobs"), help="folder that holds the jobs")
            sub.add_argument("--id", help="name of the job folder (default: made from the date and the output)")
            sub.add_argument("--review-budget", type=int, default=0)
        else:
            sub.add_argument("--job", type=Path, required=True)
        sub.add_argument("--brief", type=Path, required=True)
        sub.add_argument("--out", type=Path, help="publish the worker's output here when it succeeds")
        sub.add_argument("--owner", default=f"jobrun-{os.getpid()}")
        sub.add_argument("--ttl", type=float, default=300.0, help="seconds a claim lasts without a sign of life")
        sub.add_argument("--timeout", type=float, help="stop the worker after this many seconds")
        sub.add_argument("--min-bytes", type=int, default=1)
        sub.add_argument("command", nargs="+", help="the worker, after --")
    for name in ("claim", "heartbeat", "release"):
        sub = commands.add_parser(name, allow_abbrev=False)
        sub.add_argument("--job", type=Path, required=True)
        sub.add_argument("--owner", required=True)
        if name != "release":
            sub.add_argument("--ttl", type=float, default=300.0)
    sub = commands.add_parser("check", help="validate a job record", allow_abbrev=False)
    sub.add_argument("--job", type=Path, required=True)
    sub = commands.add_parser("note-attempt", help="record an attempt that jobrun did not start", allow_abbrev=False)
    sub.add_argument("--job", type=Path, required=True)
    sub.add_argument(
        "--event",
        required=True,
        help="JSON object with account, model, classification; usage and total_cost_usd optional",
    )
    sub = commands.add_parser("report", help="attempts and cost by account and model", allow_abbrev=False)
    sub.add_argument("--jobs", type=Path, action="append", help="folder to search (repeatable; default: jobs)")
    sub.add_argument("--since", type=_day, help="date, YYYY-MM-DD")
    sub.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point; returns the exit code."""
    args = _parser().parse_args(argv)
    if args.action == "run":
        return run_job(
            args.jobs,
            args.brief,
            args.command,
            job_id=args.id,
            owner=args.owner,
            out=args.out,
            ttl=args.ttl,
            timeout=args.timeout,
            min_bytes=args.min_bytes,
            review_budget=args.review_budget,
        )
    if args.action == "review":
        return review_job(
            args.job,
            args.brief,
            args.command,
            owner=args.owner,
            out=args.out,
            ttl=args.ttl,
            timeout=args.timeout,
            min_bytes=args.min_bytes,
        )
    if args.action == "report":
        result = report(args.jobs or [Path("jobs")], args.since)
        print(json.dumps(result, indent=2, ensure_ascii=False)) if args.json else print_report(result)
        return 0
    if args.action == "check":
        errors = validate_job(json.loads((args.job / "job.json").read_text(encoding="utf-8")))
        print(Result(not errors, "valid" if not errors else "not valid", {"errors": errors}).show())
        return 1 if errors else 0
    if args.action == "claim":
        result = acquire_claim(args.job, args.owner, args.ttl)
    elif args.action == "heartbeat":
        result = heartbeat(args.job, args.owner, args.ttl)
    elif args.action == "release":
        result = release_claim(args.job, args.owner)
    else:
        try:
            result = note_attempt(args.job, json.loads(args.event))
        except ValueError as error:
            result = Result(False, f"the event is not JSON: {error}")
    print(result.show())
    return 0 if result.ok else 2


if __name__ == "__main__":
    sys.exit(main())
