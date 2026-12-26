#!/usr/bin/env python3
"""Start or resume the Claude session of one vault task (the shell command `ct`).

    ct <task-id> [focus words ...]   start a session named project_task-id[_focus]
    ct -r <task-id>                  resume the session of that task
    ct -p <project> <task-id> ...    choose the project item of the name yourself

The task is the checkbox line that ends with ^<task-id>: first in the project plans and
the monthly and yearly notes, then in the daily notes, newest first. A daily-note copy of
a task (a line with "%% src: <file>#^<id> %%") leads to the task it copies, and the
session is named after that task. The session opens in the folder that owns the task: the
code project of a project task, otherwise the vault. With -p: `agent` opens the home
folder, `vault` the vault, a project name its code folder, and any other label the
current folder.

-r finds the sessions whose name holds the task ID as a whole item. The name is the one
the session started with (`claude -n`, read from the start of its transcript) unless a
later /rename is in ~/.claude/history.jsonl. Only the private account is searched.
"""

import argparse
import datetime as dt
import importlib.util
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

HOME = Path.home()
# Always through this link: it gives the vault the one spelling its sessions are stored under.
VAULT = HOME / "20_Notes"
HISTORY = HOME / ".claude" / "history.jsonl"
STORES = HOME / ".claude" / "projects"

ID = r"[A-Za-z0-9-]+"
CHECKBOX = re.compile(r"^\s*[-*+] \[.\] ")
SOURCE = re.compile(rf"%%\s*src:\s*(.+?)#\^({ID})\s*%%")
PROJECT_NOTE = re.compile(r"10_Projects/([^/\]|#]+)/([^/\]|#]+)/")
# A transcript names the session in its first rows when it started with a name, and gives
# its folder within the first 32 kB (measured on 78 such sessions, 2026-12-25).
HEAD_BYTES = 65536
TITLE = re.compile(rb'"type":"custom-title","customTitle":"([^"\\]*)"')
CWD = re.compile(rb'"cwd":("(?:[^"\\]|\\.)*")')

# find_root.CODE_KEY reads the code_root line of a vault project's README.
_spec = importlib.util.spec_from_file_location(
    "find_root",
    HOME / ".claude" / "skills" / "research-note" / "scripts" / "find_root.py",
)
find_root = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(find_root)


@dataclass(slots=True)
class Task:
    """A task line in the vault.

    `task_id` is the block ID at the end of the line. `alias` is the block ID of the
    daily-note copy the user gave, when the line was found through that copy.
    """

    path: str  # relative to the vault
    line: int  # 1-based
    text: str
    task_id: str
    alias: str = ""


@dataclass(slots=True)
class Session:
    """A Claude session: its ID, launch folder ("" if unknown), current name, last use."""

    session_id: str
    folder: str
    name: str
    last: dt.datetime
    live: bool  # its transcript still exists, so it can be resumed


def slug(text: str) -> str:
    """One item of a session name: lowercase letters, digits and hyphens."""
    text = re.sub(r"[^a-z0-9-]", "", re.sub(r"[\s_]+", "-", text.lower()))
    return re.sub(r"-{2,}", "-", text).strip("-")


def _hits(vault: Path, rel: str, task_id: str) -> list[Task]:
    """The checkbox lines of one file that end with ^task_id."""
    end = re.compile(rf"\^{re.escape(task_id)}\s*$")
    try:
        lines = (vault / rel).read_text(errors="replace").splitlines()
    except OSError:
        return []
    return [
        Task(rel, n, s, task_id)
        for n, s in enumerate(lines, 1)
        if CHECKBOX.match(s) and end.search(s)
    ]


def find_task(vault: Path, task_id: str) -> list[Task]:
    """Find the task line with a block ID.

    Parameters
    ----------
    vault : Path
        The vault root.
    task_id : str
        The block ID without the caret.

    Returns
    -------
    list of Task
        Every match in the project plans and the monthly and yearly notes. If there is
        none there, the matches in the newest daily note that has one; a daily-note copy
        that names its source is replaced by the source line when that line still exists.
        One element is the normal case; an empty list means not found, several mean the
        ID is not unique.
    """
    patterns = (
        "10_Projects/*/*/ResearchPlan.md",
        "60_Logs/03_Monthly/*.md",
        "60_Logs/04_Yearly/*.md",
    )
    owners = sorted(str(p.relative_to(vault)) for g in patterns for p in vault.glob(g))
    found = [t for rel in owners for t in _hits(vault, rel, task_id)]
    if found:
        return found
    daily = sorted(
        (str(p.relative_to(vault)) for p in vault.glob("60_Logs/01_Daily/*.md")),
        reverse=True,
    )
    copies = next((c for rel in daily if (c := _hits(vault, rel, task_id))), [])
    for i, copy in enumerate(copies):
        m = SOURCE.search(copy.text)
        source = _hits(vault, m.group(1), m.group(2)) if m else []
        if len(source) == 1:
            source[0].alias = task_id
            copies[i] = source[0]
    return copies


def code_folder(vault: Path, home: Path, bucket: str, project: str) -> Path | None:
    """The code folder a vault project names in its README (`code_root:`), if it exists."""
    readme = vault / "10_Projects" / bucket / project / "README.md"
    if not readme.exists():
        return None
    m = find_root.CODE_KEY.search(readme.read_text(errors="ignore"))
    folder = home / m.group(1).strip().strip("\"'") if m else None
    return folder if folder and folder.is_dir() else None


def place(
    task: Task, vault: Path, home: Path, cwd: Path, project: str = ""
) -> tuple[Path, str]:
    """Where the session of a task opens, and the project item of its name.

    Parameters
    ----------
    task : Task
        The task line.
    vault, home, cwd : Path
        The vault root, the home folder and the current folder.
    project : str
        The -p value; empty to derive the project from the task.

    Returns
    -------
    folder : Path
    label : str
        Without -p: the code folder and its name for a task in a project plan or one that
        links into a project's notes (the vault and the project's name when the project
        has no code folder); otherwise the vault and "vault".
    """
    if project:
        label = slug(project)
        if label in ("agent", "vault"):
            return (home if label == "agent" else vault), label
        for readme in vault.glob("10_Projects/*/*/README.md"):
            bucket, name = readme.parts[-3:-1]
            folder = code_folder(vault, home, bucket, name)
            if folder and label in (slug(name), slug(folder.name)):
                return folder, label
        return cwd, label
    m = PROJECT_NOTE.match(task.path) or PROJECT_NOTE.search(task.text)
    if not m:
        return vault, "vault"
    folder = code_folder(vault, home, m.group(1), m.group(2))
    return (folder, slug(folder.name)) if folder else (vault, slug(m.group(2)))


def session_name(label: str, task_id: str, focus: list[str]) -> str:
    """`project_task-ID[_focus]`: `_` between the items, the block ID copied exactly."""
    return "_".join(x for x in (label, task_id, slug(" ".join(focus))) if x)


def opener(task: Task) -> str:
    """The first prompt of a session started here."""
    also = f" Its copy in the daily note is ^{task.alias}." if task.alias else ""
    return (
        f"This session is for the vault task ^{task.task_id} "
        f"(~/20_Notes/{task.path}, line {task.line}).{also} Read that line and the notes "
        "it links to, tell me the objective in a few lines, then wait for my instructions."
    )


def _renames(history: Path) -> dict[str, Session]:
    """Per session in the prompt history: folder, last prompt time, last /rename name."""
    seen: dict[str, Session] = {}
    try:
        lines = history.read_text(errors="replace").splitlines()
    except OSError:
        return seen
    for raw in lines:
        try:
            row = json.loads(raw)
            sid, text = row["sessionId"], row["display"]
            when = dt.datetime.fromtimestamp(row["timestamp"] / 1000)
        except (ValueError, KeyError, TypeError):
            continue  # a damaged line: many sessions append to this file
        s = seen.setdefault(sid, Session(sid, row.get("project", ""), "", when, False))
        s.last = max(s.last, when)
        if text.startswith("/rename ") and text.split(None, 1)[1].strip():
            s.name = text.split(None, 1)[1].strip()
    return seen


def sessions(history: Path, stores: Path, ids: set[str]) -> list[Session]:
    """The sessions of a task, newest first.

    A session belongs to the task when its current name holds one of the IDs as a whole
    item (`nt65` is not in `x_nt650`). The current name is the last /rename in the prompt
    history, else the name the session started with, read from the first HEAD_BYTES of
    its transcript. A prompt given on the command line is not in the history, so a
    session started with a name and never renamed is known only from its transcript.

    Parameters
    ----------
    history : Path
        Claude Code's history.jsonl: one typed prompt per line with folder and session ID.
    stores : Path
        Claude Code's projects folder: `<launch folder>/<session ID>.jsonl` transcripts.
    ids : set of str
        Block IDs of the task: its own and, if known, its daily-note copy's.

    Returns
    -------
    list of Session
        `live` is False for a session whose transcript is gone.
    """
    seen = _renames(history)
    for path in stores.glob("*/*.jsonl"):
        s = seen.get(path.stem)
        if s is None:
            s = seen[path.stem] = Session(path.stem, "", "", dt.datetime.min, False)
        s.live = True
        try:
            s.last = max(s.last, dt.datetime.fromtimestamp(path.stat().st_mtime))
            if s.name and s.folder:
                continue
            with path.open("rb") as f:
                head = f.read(HEAD_BYTES)
        except OSError:
            continue
        title, cwd = TITLE.search(head), CWD.search(head)
        if title and not s.name:
            s.name = title.group(1).decode(errors="replace")
        if cwd and not s.folder:
            s.folder = json.loads(cwd.group(1))
    mine = [s for s in seen.values() if ids & set(s.name.split("_"))]
    return sorted(mine, key=lambda s: s.last, reverse=True)


def _tilde(path: Path | str) -> str:
    return re.sub(rf"^{re.escape(str(HOME))}(?=/|$)", "~", str(path))


def _run(folder: Path, args: list[str]) -> None:
    """Replace this process by `claude` running in `folder`."""
    claude = shutil.which("claude")
    if not claude:
        sys.exit("claude is not on PATH")
    os.chdir(folder)
    # exec drops what is still buffered when the output is not a terminal
    sys.stdout.flush()
    os.execv(claude, [claude, *args])


def resume(task_id: str, ids: set[str]) -> int:
    """Resume the task's session; with several, the one picked from a list."""
    found = sessions(HISTORY, STORES, ids)
    live = [s for s in found if s.live]
    if not live:
        gone = f" ({len(found)} found, but their transcripts are gone)" if found else ""
        print(
            f"no session to resume for ^{task_id}{gone}; start one with: ct {task_id}",
            file=sys.stderr,
        )
        return 1
    pick = live[0]
    if len(live) > 1:
        for n, s in enumerate(live, 1):
            print(f"{n:3d}  {s.last:%Y-%m-%d}  {s.name}  {_tilde(s.folder)}")
        try:
            answer = input("resume which? [1] ").strip() or "1"
        except EOFError:
            answer = "1"
        if not answer.isdigit() or not 1 <= int(answer) <= len(live):
            print("no such row; nothing resumed", file=sys.stderr)
            return 1
        pick = live[int(answer) - 1]
    folder = Path(pick.folder) if pick.folder else Path.cwd()
    if not folder.is_dir():
        print(f"its folder {pick.folder} is gone; resuming from here", file=sys.stderr)
        folder = Path.cwd()
    _run(folder, ["-r", pick.session_id])
    return 0  # not reached


def main(argv: list[str] | None = None) -> int:
    """Start or resume as the command line says; return the exit status if neither happens."""
    ap = argparse.ArgumentParser(
        prog="ct",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument(
        "-r", "--resume", action="store_true", help="resume the task's session"
    )
    ap.add_argument(
        "-p",
        "--project",
        default="",
        help="project item of the name: agent, vault, a project, or any label",
    )
    ap.add_argument("task_id", help="the task's block ID, with or without ^")
    ap.add_argument("focus", nargs="*", help="words for the focus item of the name")
    a = ap.parse_args(argv)
    task_id = a.task_id.lstrip("^")
    if not re.fullmatch(ID, task_id):
        ap.error(f"{a.task_id!r} is not a block ID (letters, digits and hyphens)")
    if not (VAULT / "60_Logs").is_dir():
        print(
            f"{VAULT} is not the vault (is the ~/20_Notes link missing?)",
            file=sys.stderr,
        )
        return 1

    found = find_task(VAULT, task_id)
    ids = {task_id} | {x for t in found for x in (t.task_id, t.alias) if x}
    if (
        a.resume
    ):  # also for a task line that is gone: the session name still holds the ID
        return resume(task_id, ids)
    if not found:
        print(
            f"no task line ends with ^{task_id} in the project plans or the monthly, "
            "yearly or daily notes",
            file=sys.stderr,
        )
        return 1
    if len(found) > 1:
        print(f"^{task_id} is on {len(found)} task lines:", file=sys.stderr)
        for t in found:
            print(f"  {t.path}:{t.line}  {t.text.strip()[:90]}", file=sys.stderr)
        return 2

    task = found[0]
    folder, label = place(task, VAULT, HOME, Path.cwd(), a.project)
    name = session_name(label, task.task_id, a.focus)
    print(f"task    ^{task.task_id}  {task.path}:{task.line}")
    print(f"        {task.text.strip()[:110]}")
    print(f"folder  {_tilde(folder)}\nname    {name}")
    earlier = [s for s in sessions(HISTORY, STORES, ids) if s.live]
    if earlier:
        s = earlier[0]
        print(
            f"note    {len(earlier)} earlier session(s) for this task, newest "
            f"{s.last:%Y-%m-%d} {s.name}; resume with: ct -r {task_id}"
        )
    _run(folder, ["-n", name, opener(task)])
    return 0  # not reached


if __name__ == "__main__":
    sys.exit(main())
