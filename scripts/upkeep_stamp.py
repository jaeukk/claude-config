#!/usr/bin/env python3
"""Record when an upkeep job last succeeded, for the Machines section of the vault's daily note.

    upkeep_stamp.py hangang_touch   the Hangang scratch keep-alive verified a touch just now
    upkeep_stamp.py backup          sync2E finished on this machine just now

The dates go to 60_Logs/06_Machine/upkeep.json in the vault (~/20_Notes). Only dates are stored:
the reader works out "days left" and "days ago" when a note is opened, so nothing has to run
every morning. The Hangang date is one value for all machines (the touch acts on the cluster);
the backup date is kept per host name, because each machine backs up to its own drive.
"""

import argparse
import datetime as dt
import json
import socket
import sys
from pathlib import Path

JOBS = ("hangang_touch", "backup")
UPKEEP = Path.home() / "20_Notes" / "60_Logs" / "06_Machine" / "upkeep.json"


def record(path: Path, job: str, when: str, host: str) -> dict:
    """Set the date of one job in the upkeep file and return the file's new content.

    Parameters
    ----------
    path : Path
        The upkeep file. Created if missing; its folder must exist.
    job : str
        One of JOBS.
    when : str
        ISO 8601 time with a UTC offset.
    host : str
        This machine's name; the key of a "backup" date.

    Raises
    ------
    ValueError
        Unknown job, or an existing file that is not the expected JSON object. The file is
        left as it is, so the other job's date is not lost.
    """
    if job not in JOBS:
        raise ValueError(f"unknown job {job!r}; expected one of {', '.join(JOBS)}")
    data = {"version": 1}
    if path.exists():
        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError as e:
            raise ValueError(f"{path} is not valid JSON ({e}); fix or delete it") from e
        if not isinstance(data, dict) or data.get("version") != 1:
            raise ValueError(f"{path} is not a version 1 upkeep file; fix or delete it")
    if job == "backup":
        hosts = data.setdefault("backup", {})
        if not isinstance(hosts, dict):
            raise ValueError(f'{path}: "backup" is not an object; fix or delete it')
        hosts[host] = when
    else:
        data[job] = when
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    tmp.replace(path)
    return data


def main(argv: list[str] | None = None) -> int:
    """Record the job named on the command line as finished now; return the exit status."""
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("job", choices=JOBS)
    job = ap.parse_args(argv).job
    if not UPKEEP.parent.is_dir():
        print(
            f"{UPKEEP.parent} not found (is ~/20_Notes the vault link?); nothing recorded",
            file=sys.stderr,
        )
        return 1
    now = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    try:
        record(UPKEEP, job, now, socket.gethostname())
    except (ValueError, OSError) as e:
        print(f"upkeep date not recorded: {e}", file=sys.stderr)
        return 1
    print(f"recorded {job} at {now} in {UPKEEP}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
