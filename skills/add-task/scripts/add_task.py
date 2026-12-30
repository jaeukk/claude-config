#!/usr/bin/env python3
"""Add one dated task line to the Obsidian vault, and optionally its copy in today's daily note.

Usage::

    add_task.py add --to monthly --text "report the business trip" --due Monday --id trip-report
    add_task.py add --to plan:Optics --under "Manuscript" --text "revise the draft" --due "Nov. 21" --pomodoros 5
    add_task.py add --to plan --parent mtg1214 --id mtg1214-lloyd --text "..." --due 2026-12-20
    add_task.py add --to monthly --text "..." --due tomorrow --dump      # also copied to today's Brain dumps
    add_task.py date "next Sunday"                                       # 2026-12-27 Sunday

``add`` prints one JSON object and exits 0 when the line is written. It exits 2 and writes nothing when it
refuses; the reason is on standard error. Only the inserted line differs in the file afterwards.
"""

import argparse
import json
import os
import random
import re
import runpy
import sys
from datetime import date, timedelta
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[2]
MONTHLY_SECTION = "New or Redistributed Goals in this monthly note"
PLAN_SECTION = "Tasks"
OWNERS = (
    "10_Projects/*/*/ResearchPlan.md",
    "60_Logs/03_Monthly/*.md",
    "60_Logs/04_Yearly/*.md",
)
ID = r"[A-Za-z0-9-]+"
BLOCK_ID = re.compile(rf"\^({ID})\s*$")
ITEM = re.compile(r"^(\s*)([-*+]) ")
CHECKBOX = re.compile(r"^\s*[-*+] \[.\] ")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
FENCE = re.compile(r"^\s*(```|~~~)")
WIKILINK = re.compile(r"\[\[[^\]\n]*\]\]")
FIELD_SIGNS = "➕🛫⏳📅✅❌🔁🍅"
# The daily note's copy of a task, as 99_SYSTEM/scripts/dv/braindump.js writes and reads it.
DUMP_HEAD = re.compile(r"^##\s+Brain dumps\b", re.IGNORECASE)
DUMP_ITEM = re.compile(r"^-\s*\[(.)\]\s*(.*)$")
DUMP_TOKENS = re.compile(
    r"%%\s*(?:src:\s*.+#\^[A-Za-z0-9-]+|mid:\s*[A-Za-z0-9-]+|pushed:\s*\d+)\s*%%"
)
DUMP_MID = re.compile(r"%%\s*mid:\s*([A-Za-z0-9-]+)\s*%%")
DUMP_POMO = re.compile(r"\[🍅::\s*(\d+)\s*/\s*(\d+)\s*\]")


class Refusal(Exception):
    """A request that is not carried out; nothing has been written."""


def resolve_date(expr: str, today: date) -> date:
    """Turn a date as the owner writes it into a calendar date.

    Parameters
    ----------
    expr : str
        ``2026-12-31``, ``today``, ``tomorrow``, a weekday (``Monday``, ``next Sun``), a month and day
        (``Dec. 15``, ``15 December``, ``Jan 24, 2027``) or month-day numbers (``12/23``, ``11-10``).
    today : date
        The day the expression is read on.

    Returns
    -------
    date
        A weekday is its first occurrence from today on, today included; with ``next`` it is the first
        one after today. A month and day without a year is the first such date from today on.

    Raises
    ------
    Refusal
        If the expression is not one of these forms or names no real date.
    """
    s = re.sub(r"[.,]", " ", expr.strip().lower())
    later = bool(re.search(r"\bnext\b", s))
    s = re.sub(r"\b(on|by|this|next|coming)\b", " ", s)
    s = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", s)
    words = s.split()
    try:
        if len(words) == 1 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", words[0]):
            return date.fromisoformat(words[0])
        if words in (["today"], ["tomorrow"]):
            return today + timedelta(days=words == ["tomorrow"])
        if len(words) == 1 and (day := _weekday(words[0])) is not None:
            ahead = (day - today.weekday()) % 7
            return today + timedelta(days=ahead or 7 * later)
        year = None
        if len(words) == 3 and re.fullmatch(r"\d{4}", words[2]):
            year, words = int(words[2]), words[:2]
        if len(words) == 1 and (m := re.fullmatch(r"(\d{1,2})[-/](\d{1,2})", words[0])):
            month, day = int(m.group(1)), int(m.group(2))
        elif len(words) == 2 and (month := _month(words[0])) and words[1].isdigit():
            day = int(words[1])
        elif len(words) == 2 and (month := _month(words[1])) and words[0].isdigit():
            day = int(words[0])
        else:
            raise ValueError
        if year:
            return date(year, month, day)
        for candidate in range(
            today.year, today.year + 9
        ):  # 9 years reach the next 29 February
            if _real(candidate, month, day) and date(candidate, month, day) >= today:
                return date(candidate, month, day)
        raise ValueError
    except ValueError:
        raise Refusal(f'cannot read the date "{expr}": give it as YYYY-MM-DD') from None


def _real(year: int, month: int, day: int) -> bool:
    try:
        date(year, month, day)
    except ValueError:
        return False
    return True


def _weekday(word: str) -> int | None:
    names = (
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    )
    hits = [i for i, n in enumerate(names) if len(word) >= 3 and n.startswith(word)]
    return hits[0] if len(hits) == 1 else None


def _month(word: str) -> int | None:
    names = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
             "november", "december")  # fmt: skip
    hits = [
        i
        for i, n in enumerate(names, 1)
        if len(word) >= 3 and (n.startswith(word) or word == "sept" and i == 9)
    ]
    return hits[0] if len(hits) == 1 else None


def _balanced(text: str) -> bool:
    depth = 0
    for c in text:
        depth += (c == "[") - (c == "]")
        if depth < 0:
            return False
    return depth == 0


def check_text(text: str) -> str:
    """Return the task text if it is safe on a task line; raise Refusal otherwise.

    The daily note's copy embeds the text between its own ``%% ... %%`` tokens, and the Tasks plugin reads
    the date signs, so a text that contains them would corrupt a note that git does not track.
    """
    text = text.strip()
    plain = WIKILINK.sub("", text)
    problems = [
        why
        for bad, why in (
            (not text, "the text is empty"),
            (re.search(r"[\r\n\t]", text), "the text must be one line without tabs"),
            ("%%" in text, 'the text contains "%%"'),
            ("#task" in text, 'the text contains "#task"'),
            ("|" in plain, 'the text contains "|" outside a [[wikilink]]'),
            (not _balanced(plain), "the square brackets are not balanced"),
            (
                any(c in text for c in FIELD_SIGNS),
                "the text contains a date or Pomodoro sign; use the options",
            ),
            (
                re.search(rf"(^|\s)\^{ID}$", text),
                "the text ends with a block ID; use --id",
            ),
        )
        if bad
    ]
    if problems:
        raise Refusal("; ".join(problems))
    return text


def _lines(text: str) -> list[str]:
    """Split on line feeds only, so that joining with a line feed gives the text back exactly."""
    return text.split("\n")


def headings(lines: list[str]) -> list[tuple[int, int, str]]:
    """Index, level and text of every heading outside the front matter and code fences."""
    out, fenced = [], False
    start = 0
    if lines and lines[0].rstrip("\r") == "---":
        start = next(
            (i + 1 for i in range(1, len(lines)) if lines[i].rstrip("\r") == "---"), 0
        )
    for i in range(start, len(lines)):
        line = lines[i].rstrip("\r")
        if FENCE.match(line):
            fenced = not fenced
        elif not fenced and (m := HEADING.match(line)):
            out.append((i, len(m.group(1)), m.group(2)))
    return out


def _width(indent: str) -> int:
    return len(indent.expandtabs(4))


def _fenced(lines: list[str]) -> list[bool]:
    """For each line, whether it opens, closes or lies inside a code fence."""
    out, inside = [], False
    for line in lines:
        mark = bool(FENCE.match(line))
        out.append(inside or mark)
        inside ^= mark
    return out


def _block_end(lines: list[str], i: int) -> int:
    """Index after the list item at ``i`` and the deeper-indented lines that belong to it.

    Blank lines between them belong to it too; blank lines after the last of them do not.
    """
    own = _width(ITEM.match(lines[i]).group(1))
    end = i + 1
    for j in range(i + 1, len(lines)):
        if not lines[j].strip():
            continue
        if _width(lines[j][: len(lines[j]) - len(lines[j].lstrip())]) <= own:
            break
        end = j + 1
    return end


def place_in_section(
    lines: list[str], under: str, exact: bool = False
) -> tuple[int, str]:
    """Where a new task goes in a section, and the indentation and bullet it starts with.

    Parameters
    ----------
    lines : list of str
        The note, split on line feeds.
    under : str
        The heading text, without ``#``; case is ignored. A heading that merely contains the text is
        accepted when it is the only one.
    exact : bool
        Accept only a heading that equals the text: for a default section, which the owner did not name.

    Returns
    -------
    tuple of (int, str)
        The index to insert at: after the last list item of the section's own part (the lines before any
        deeper heading) and what belongs to it, or after the section's last text line when it has no
        list. The prefix copies that item's indentation and bullet; it is ``- `` without one.

    Raises
    ------
    Refusal
        If no heading or more than one matches.
    """
    heads = headings(lines)
    want = under.strip().strip("#").strip().casefold()
    hits = [h for h in heads if h[2].casefold() == want] or [
        h for h in heads if not exact and want in h[2].casefold()
    ]
    if len(hits) != 1:
        found = "; ".join(f'"{h[2]}"' for h in (hits or heads)) or "none"
        raise Refusal(
            f'{"several headings match" if hits else "no heading matches"} "{under}". Headings: {found}'
        )
    top = hits[0][0]
    end = next((h[0] for h in heads if h[0] > top), len(lines))
    if end == len(lines) and lines[-1] == "":
        end -= 1  # the empty element after the final line feed is not a line
    items, fenced = [], False
    for i in range(top + 1, end):
        if FENCE.match(lines[i]):
            fenced = not fenced
        elif not fenced and ITEM.match(lines[i]):
            items.append(i)
    if items:
        least = min(_width(ITEM.match(lines[i]).group(1)) for i in items)
        last = [i for i in items if _width(ITEM.match(lines[i]).group(1)) == least][-1]
        m = ITEM.match(lines[last])
        return min(_block_end(lines, last), end), f"{m.group(1)}{m.group(2)} "
    at = end
    while at > top + 1 and not lines[at - 1].strip():
        at -= 1
    return at, "- "


def place_under_parent(lines: list[str], parent: str) -> tuple[int, str]:
    """Where a subtask of the task with block ID ``parent`` goes, and its indentation and bullet.

    Returns
    -------
    tuple of (int, str)
        The index after the parent's last existing subtask, and a prefix one tab deeper than the parent
        (or the indentation and bullet of its first existing subtask).

    Raises
    ------
    Refusal
        If the file has no checkbox item outside code fences, or more than one, that ends with ``^parent``.
    """
    fenced = _fenced(lines)
    hits = [
        i
        for i, raw in enumerate(lines)
        if not fenced[i]
        and CHECKBOX.match(raw)
        and (m := BLOCK_ID.search(raw.rstrip("\r")))
        and m.group(1) == parent
    ]
    if len(hits) != 1:
        raise Refusal(
            f"{len(hits)} task lines (checkbox items outside code blocks) end with ^{parent} in this file; "
            "a parent must be exactly one"
        )
    i, end = hits[0], _block_end(lines, hits[0])
    m = ITEM.match(lines[i])
    child = next(
        (c for j in range(i + 1, end) if not fenced[j] and (c := ITEM.match(lines[j]))),
        None,
    )
    return (
        end,
        f"{child.group(1)}{child.group(2)} "
        if child
        else f"{m.group(1)}\t{m.group(2)} ",
    )


def block_ids(vault: Path) -> dict[str, list[str]]:
    """Where each block ID ends a line in the project plans and the monthly and yearly notes, as ``path:line``."""
    found: dict[str, list[str]] = {}
    for pattern in OWNERS:
        for path in sorted(vault.glob(pattern)):
            rel = path.relative_to(vault).as_posix()
            text = path.read_text(encoding="utf-8", errors="replace")
            for n, raw in enumerate(text.split("\n"), 1):
                if m := BLOCK_ID.search(raw.rstrip("\r")):
                    found.setdefault(m.group(1), []).append(f"{rel}:{n}")
    return found


def make_id(
    text: str, wanted: str | None, taken: dict[str, list[str]], today: date
) -> str:
    """The block ID of the new task: ``wanted`` if free, else a slug of the text made unique with a number.

    Raises
    ------
    Refusal
        If ``wanted`` is not letters, digits and hyphens, or is already used.
    """
    if wanted is not None:
        wanted = wanted.lstrip("^")
        if not re.fullmatch(ID, wanted):
            raise Refusal(
                f'the ID "{wanted}" may hold letters, digits and hyphens only'
            )
        if wanted in taken:
            raise Refusal(
                f"the ID ^{wanted} is already used at {', '.join(taken[wanted])}; choose another"
            )
        return wanted
    words = re.findall(
        r"[a-z0-9]+", re.sub(r"\([^)]*\)|\[\[[^\]]*\]\]", " ", text.lower())
    )[:5]
    base = "-".join(words)[:40].rstrip("-") or f"task-{today:%Y%m%d}"
    return next(
        c for c in (base, *(f"{base}-{n}" for n in range(2, 10**6))) if c not in taken
    )


def task_line(prefix: str, text: str, task_id: str, today: date, start: date, due: date,
              scheduled: date | None = None, pomodoros: int | None = None) -> str:  # fmt: skip
    """The task line in the vault's field order: text, Pomodoro field, ``#task``, dates, block ID last."""
    pomo = f" [🍅:: 0/{pomodoros}]" if pomodoros else ""
    sched = f" ⏳ {scheduled}" if scheduled else ""
    return f"{prefix}[ ] {text}{pomo} #task ➕ {today} 🛫 {start}{sched} 📅 {due} ^{task_id}"


def mirror_line(
    text: str,
    source: str,
    task_id: str,
    estimate: int,
    taken: set[str],
    rng: random.Random,
) -> str:
    """The daily note's copy of a task, in the format of braindump.js (the Pomodoro field must stay last)."""
    mid = None
    while mid is None or mid in taken:
        mid = "m" + "".join(rng.choices("0123456789abcdefghijklmnopqrstuvwxyz", k=8))
    return f"- [ ] {text} %% src: {source}#^{task_id} %% %% mid: {mid} %% %% pushed: 0 %% [🍅:: 0/{estimate}]"


def place_dump(lines: list[str], text: str) -> int:
    """Index for a new copy at the end of ``## Brain dumps``; Refusal if the section or a same-text copy bars it."""
    top = next((i for i, raw in enumerate(lines) if DUMP_HEAD.match(raw)), None)
    if top is None:
        raise Refusal("the daily note has no ## Brain dumps heading")
    end = next(
        (i for i in range(top + 1, len(lines)) if re.match(r"^#{1,6}\s+", lines[i])),
        len(lines),
    )
    if end == len(lines) and lines[-1] == "":
        end -= 1
    for raw in lines[top + 1 : end]:
        if (m := DUMP_ITEM.match(raw.rstrip("\r"))) and " ".join(
            DUMP_POMO.sub("", DUMP_TOKENS.sub("", m.group(2))).split()
        ) == text:
            raise Refusal("already in Brain dumps")
    while end > top + 1 and not lines[end - 1].strip():
        end -= 1
    return end


def insert_line(path: Path, raw: bytes, lines: list[str], at: int, line: str) -> None:
    """Write the note with ``line`` inserted at index ``at``, unless the file changed since ``raw`` was read.

    The new content goes to a hidden file in the same folder and replaces the note in one step, so an
    interrupted write leaves the note as it was.
    """
    ending = "\r" if lines[0].endswith("\r") else ""
    if at == len(lines):  # after a last line that has no line feed
        new = [
            *lines[:-1],
            lines[-1] + ("" if lines[-1].endswith("\r") else ending),
            line,
        ]
    else:
        new = [*lines[:at], line + ending, *lines[at:]]
    data = "\n".join(new).encode("utf-8")
    scratch = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        scratch.write_bytes(data)
        if path.read_bytes() != raw:
            raise Refusal(
                f"{path.name} changed while the line was prepared; run the command again"
            )
        os.replace(scratch, path)
    finally:
        scratch.unlink(missing_ok=True)


def _inside(vault: Path, path: Path) -> Path:
    """Return ``path`` if it is a file of the vault itself; Refusal for a link or a path that leads outside."""
    if path.is_symlink() or not path.resolve().is_relative_to(vault.resolve()):
        raise Refusal(
            f"{path} is a link or lies outside the vault; nothing is written there"
        )
    return path


def _read(path: Path) -> tuple[bytes, list[str]]:
    raw = path.read_bytes()
    try:
        return raw, _lines(raw.decode("utf-8"))
    except UnicodeDecodeError:
        raise Refusal(f"{path} is not UTF-8 text") from None


def destination(
    vault: Path, finder: dict, to: str, today: date, cwd: Path, home: Path
) -> Path:
    """The note that ``--to`` names: this or a named month's note, this year's note, or a project's plan."""
    kind, _, name = to.partition(":")
    if kind == "monthly" and re.fullmatch(r"(\d{4}-\d{2})?", name):
        path = vault / "60_Logs/03_Monthly" / f"{name or f'{today:%Y-%m}'}.md"
    elif kind == "yearly" and not name:
        path = vault / "60_Logs/04_Yearly" / f"{today:%Y}.md"
    elif kind == "plan":
        root = finder["resolve"](cwd, home, name or None)
        if not isinstance(root, Path):
            names = ", ".join(p.name for p in root) or "none"
            raise Refusal(f"which project? Give --to plan:<project>. Projects: {names}")
        path = root / "ResearchPlan.md"
    else:
        raise Refusal(
            f'--to is "monthly", "monthly:YYYY-MM", "yearly", "plan" or "plan:<project>", not "{to}"'
        )
    if not path.is_file():
        raise Refusal(f"{path} does not exist; this command never creates a note")
    return path


def add(
    args: argparse.Namespace, today: date, cwd: Path, home: Path, rng: random.Random
) -> dict:
    """Carry out ``add``; returns the report that ``main`` prints. Raises Refusal before anything is written."""
    skills = SKILLS if (SKILLS / "research-note").is_dir() else home / ".claude/skills"
    finder = runpy.run_path(str(skills / "research-note/scripts/find_root.py"))
    override = os.environ.get("OBSIDIAN_VAULT")
    if override is not None and not (
        override and (Path(override) / "20_Notes_Policy.md").is_file()
    ):
        # The resolver would pass over it, also when it is empty, and write to the owner's real vault.
        raise Refusal(
            f'$OBSIDIAN_VAULT ("{override}") is not a vault; correct or unset it'
        )
    vault = finder["vault"](home)
    if vault is None:
        raise Refusal("vault not found; set $OBSIDIAN_VAULT")
    text = check_text(args.text)
    start = resolve_date(args.start, today) if args.start else today
    due = resolve_date(args.due, today)
    scheduled = resolve_date(args.scheduled, today) if args.scheduled else None
    if not start <= (scheduled or start) <= due:
        raise Refusal(
            f"the dates are out of order: start {start}, scheduled {scheduled}, due {due}"
        )
    if args.pomodoros is not None and args.pomodoros < 1:
        raise Refusal("--pomodoros is a count of 1 or more")
    if args.parent and args.under:
        raise Refusal("give --parent or --under, not both")
    ids = block_ids(vault)
    parent = args.parent.lstrip("^") if args.parent else None
    if args.to:
        path = destination(vault, finder, args.to, today, cwd, home)
    elif parent:
        notes = sorted({place.rsplit(":", 1)[0] for place in ids.get(parent, [])})
        if len(notes) != 1:
            raise Refusal(
                f"^{parent} is in {len(notes)} notes ({', '.join(notes) or 'none'}); give --to"
            )
        path = vault / notes[0]
    else:
        raise Refusal("--to is needed, unless --parent names the task to put it under")
    raw, lines = _read(_inside(vault, path))
    if parent:
        at, prefix = place_under_parent(lines, parent)
    else:
        default = (
            MONTHLY_SECTION
            if args.to.startswith("monthly")
            else PLAN_SECTION
            if args.to.startswith("plan")
            else None
        )
        if not (args.under or default):
            raise Refusal("--under <heading> is needed for this note")
        at, prefix = place_in_section(
            lines, args.under or default, exact=not args.under
        )
    if args.dump:  # the daily note's copy finds its source only on a dash line (braindump.js, SRC_TASK)
        prefix = prefix[:-2] + "- "
    task_id = make_id(text, args.id, ids, today)
    line = task_line(
        prefix, text, task_id, today, start, due, scheduled, args.pomodoros
    )
    rel = path.relative_to(vault).as_posix()
    report = {"file": rel, "line": at + 1, "id": task_id, "task": line.strip(), "start": f"{start} {start:%A}",
              "due": f"{due} {due:%A}", "written": not args.dry_run, "dump": None}  # fmt: skip
    if not args.dry_run:
        insert_line(path, raw, lines, at, line)
    if args.dump:
        daily = vault / "60_Logs/01_Daily" / f"{today}.md"
        try:
            if not daily.is_file():
                raise Refusal(f"today's daily note {daily.name} does not exist")
            draw, dlines = _read(_inside(vault, daily))
            if any(raw_line.endswith("\r") for raw_line in dlines):
                raise Refusal(
                    f"{daily.name} has CRLF line endings, in which the dashboard finds no copy"
                )
            dat = place_dump(dlines, " ".join(text.split()))
            mids = {
                m.group(1) for raw_line in dlines if (m := DUMP_MID.search(raw_line))
            }
            copy = mirror_line(
                " ".join(text.split()),
                rel,
                task_id,
                max(1, args.pomodoros or 1),
                mids,
                rng,
            )
            if not args.dry_run:
                insert_line(daily, draw, dlines, dat, copy)
            report["dump"] = f"{daily.relative_to(vault).as_posix()} line {dat + 1}"
        except (
            Refusal,
            OSError,
        ) as why:  # the task itself is written: say so instead of failing the whole command
            report["dump"] = f"not added: {why}"
    return report


def main(argv: list[str] | None = None, today: date | None = None) -> int:
    """Command line entry; ``today`` replaces the clock in tests."""
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add", help="write one task line")
    a.add_argument(
        "--to",
        help="monthly, monthly:YYYY-MM, yearly, plan (project of this folder) or plan:<project>; not needed with --parent",
    )
    a.add_argument(
        "--under",
        help=f'heading the task goes under; default "{MONTHLY_SECTION}" in a monthly note, "{PLAN_SECTION}" in a plan',
    )
    a.add_argument(
        "--parent",
        help="block ID of the task this one is a subtask of; the line goes into that task's note",
    )
    a.add_argument(
        "--text",
        required=True,
        help="the task in plain words; a [[wikilink]] or [text](url) is fine",
    )
    a.add_argument("--start", help="default: today")
    a.add_argument(
        "--due",
        required=True,
        help='YYYY-MM-DD, or as written: Monday (today if today is one), "next Sunday" (after today), "Dec. 15", 12/23, tomorrow',
    )
    a.add_argument("--scheduled", help="the day to work on it, if given")
    a.add_argument("--pomodoros", type=int, help="estimate, written as [🍅:: 0/N]")
    a.add_argument(
        "--id",
        help="block ID, a short slug such as trip-report; default: made from the text",
    )
    a.add_argument(
        "--dump",
        action="store_true",
        help="also copy the task into today's daily note, under Brain dumps",
    )
    a.add_argument(
        "--dry-run",
        action="store_true",
        help="report the line and its place, write nothing",
    )
    d = sub.add_parser("date", help="resolve a date expression")
    d.add_argument("expression")
    args = ap.parse_args(argv)
    today = today or date.today()
    try:
        if args.cmd == "date":
            day = resolve_date(args.expression, today)
            print(f"{day} {day:%A}")
        else:
            print(
                json.dumps(
                    add(args, today, Path.cwd(), Path.home(), random.Random()),
                    ensure_ascii=False,
                    indent=1,
                )
            )
    except Refusal as why:
        print(f"refused, nothing written: {why}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
