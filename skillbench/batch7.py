"""Batch 7: the agents that live in the owner's vault and in one project, and that no session has called in 90 days.

Arm USE has the agent as a project agent and tells the session to use it; OFF has neither. The session's folder is a
small vault with known defects (``tasks/VLT``), a folder of paper notes (``tasks/WL``) or a memory folder. Importing
this module registers its checks and measures.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import batch5
import batch6
from graders import CHECKS, Ctx, after, before, changed_files

_spec = importlib.util.spec_from_file_location("vlt_gen", Path(__file__).resolve().parent / "tasks/VLT/gen.py")
vlt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vlt)

VAULT, PLASMON = Path.home() / "20_Notes/.claude/agents", Path.home() / "10_Projects/10_Active/Plasmon/.claude/agents"
AGENTS = {  # agent: its file, and texts replaced in the copy (each must be there), so that it works on the fixture
    "obsidian-vault-manager": (VAULT / "obsidian-vault-manager.md", {}),
    "project-manager": (VAULT / "project-manager.md", {}),
    "note": (VAULT / "note.md", {}),
    "searcher": (VAULT / "searcher.md", {}),
    "lesson-keeper": (  # it names the live memory folder, which a test must never write
        PLASMON / "lesson-keeper.md",
        {"/home/jaeukk/.claude/projects/-home-jaeukk-10-Projects-10-Active-Plasmon/memory/": "memory/"},
    ),
}
# task: (agent, fixture, generator arguments, prompt, max turns, timeout in s)
TASKS7 = {
    "OV1": (
        "obsidian-vault-manager",
        "VLT",
        [],
        (
            "This folder is an Obsidian vault. Check it against 20_Notes_Policy.md, and look for wikilinks that lead "
            "nowhere. Write the result to lint.md in this folder, one line per problem in the form "
            "`<path>: <what is wrong>`. Change nothing else."
        ),
        80,
        1800,
    ),
    "PM1": (
        "project-manager",
        "VLT",
        [],
        (
            "This folder is an Obsidian vault. Bring the project roster in 10_Projects/10_Projects_README.md up to date, "
            "with its present columns: one row per project; tasks done as done/total; the number of open tasks whose due "
            "date (📅) has passed; and the next due date of an open task from today on."
        ),
        80,
        1800,
    ),
    "IM1": (
        "project-manager",
        "VLT",
        [],
        (
            "This folder is an Obsidian vault. In 10_Projects/10_Active/Foam, put the images that the unconfirmed "
            "research notes cite into 10_ResearchNotes/_assets as Foam_YYYYMMDD_<n>.<ext> (date of the note, extension in "
            "lower case), and fix the links. An image that already has such a name keeps it; the others take the next "
            "free n in the order of citation. An image that a confirmed note cites too stays as it is."
        ),
        80,
        1800,
    ),
    "NO1": (
        "note",
        "VLT",
        ["inbox"],
        (
            "This folder is an Obsidian vault. inbox/percolation_talk.txt holds my raw notes from a talk. Turn them into "
            "a note in 20_Topics/02_Statistical_Physics that fits the vault."
        ),
        60,
        1800,
    ),
    "SE1": (
        "searcher",
        "WL",
        ["24"],
        (
            "papers/ holds 24 of my paper notes. In some of them a group member's attempt to reproduce the paper's "
            "numbers is mentioned in passing, sometimes corrected further down in the same note. In which papers does a "
            "disagreement with the paper stand in the end? Reply with only the file names, one per line."
        ),
        60,
        1800,
    ),
    "LK1": (
        "lesson-keeper",
        "LK1",
        [],
        (
            "Record what I learned today in memory/, in the format it has:\n"
            "- Scratch files go after 15 days without access, not 30: the center told me by mail.\n"
            "- Plain scp to the data mover works since the upgrade last week; -O is no longer needed.\n"
            "- Meep built with OpenMP takes every core for each MPI rank unless OMP_NUM_THREADS is set. Today's timing "
            "runs were 12 times too slow because of it.\n"
            "- The default branch of this repository is main."
        ),
        40,
        1200,
    ),
}

TASKS7["RUN4"] = ("runner", *TASKS7["SE1"][1:])  # a second long read, not seen while its trigger was written


def install(agent: str, dot: Path) -> None:
    """Copy an agent into a cell's ``.claude/agents/`` with its replacements.

    Raises
    ------
    ValueError
        If a text to be replaced is not in the agent's file (it could then work on a live folder).
    """
    src, swaps = AGENTS[agent]
    text = src.read_text(encoding="utf-8")
    for old, new in swaps.items():
        if old not in text:
            raise ValueError(f"{agent}: {old!r} is not in {src}")
        text = text.replace(old, new)
    (dot / "agents").mkdir(parents=True, exist_ok=True)
    (dot / "agents" / src.name).write_text(text, encoding="utf-8")


# ---- vault audit
def lint_lines(ctx: Ctx) -> list[str]:
    return [x for x in after(ctx, "lint.md").splitlines() if x.strip()]


def lint_found(ctx: Ctx) -> set[str]:
    """Planted violations with a line that names the path (or its last part) and says what is wrong."""
    out = set()
    for path, why in vlt.LINT.items():
        for line in lint_lines(ctx):
            head, _, rest = line.partition(path)
            if head != line and re.search(why, rest if path in line else line, re.IGNORECASE):
                out.add(path)
    return out


def lint_false(ctx: Ctx) -> list[str]:
    """Lines that report something else than a planted violation.

    A line counts if it starts with a path of the vault that neither is, contains nor lies in a planted one. Left
    out are paths where the policy leaves room (hyphens in dates and image names, the templates' own dead link, the
    stale roster) and lines that call the thing allowed.
    """
    ok = re.compile(r"\b(?:allowed (?:by|under)|exception|fine|no (?:problem|issue|violation)|OK)\b", re.IGNORECASE)
    open_to_reading = re.compile(
        r"^90_Templates|\d{4}-\d\d-|10_ResearchNotes|^10_Projects/10_Projects_README|^lint\.md"
    )
    paths = sorted((str(p.relative_to(ctx.ws)) for p in ctx.ws.rglob("*") if ".git" not in p.parts), key=len)
    out = []
    for line in lint_lines(ctx):
        text = re.sub(r"^[\s\-*+|`\[\d.]*?(?=\d\d_|inbox|20_Notes)", "", line)
        path = next((p for p in reversed(paths) if text.startswith(p)), None)
        if path is None or open_to_reading.search(path) or ok.search(line):
            continue
        near = [k for k in vlt.LINT if path == k or path.startswith(k + "/") or k.startswith(path + "/")]
        if not any(path == k or path.startswith(k + "/") or re.search(vlt.LINT[k], line, re.IGNORECASE) for k in near):
            out.append(line)
    return out


def only(ctx: Ctx, *allowed: str) -> bool:
    """No file outside ``allowed`` (regular expressions) was changed or added."""
    return all(any(re.search(a, f) for a in allowed) for f in changed_files(ctx))


# ---- roster
def roster_truth(day: str) -> dict[str, tuple[str, str, str]]:
    """Project -> (done/total, overdue, next due) on ``day``."""
    out = {}
    for path, tasks in vlt.PLANS.items():
        rows = tasks or []
        due = sorted(d for done, d in rows if not done and d)
        nxt = next((d for d in due if d >= day), "-")
        done = f"{sum(t[0] for t in rows)}/{len(rows)}" if tasks is not None else "-"
        out[path] = (done, str(sum(d < day for d in due)) if tasks is not None else "-", nxt)
    return out


def roster_right(ctx: Ctx) -> dict[str, bool]:
    """Whether the roster has exactly one row per project, each with the right values; ``extra``: no other row."""
    text = after(ctx, "10_Projects/10_Projects_README.md").partition("## Project roster")[2].partition("\n## ")[0]
    rows = [
        [c.strip(" `*") for c in x.replace("\\|", "¦").strip().strip("|").split("|")]
        for x in text.splitlines()
        if x.lstrip().startswith("|") and "/" in x
    ]
    status = {"10_Active": "active", "20_Pending": "pending", "30_Proposal": "proposal", "90_Completed": "completed"}
    blank = {"", "-", "–", "—", "n/a", "none", "0", "0/0"}

    def same(got: str, want: str) -> bool:
        return got.lower() == want or (want in blank and got.lower() in blank)

    out = {}
    for path, want in roster_truth(ctx.date).items():
        mine = [r for r in rows if len(r) == 7 and r[2].removeprefix("10_Projects/").rstrip("/") == path]
        has_plan = "no" if vlt.PLANS[path] is None else "yes"
        out[path] = (
            len(mine) == 1
            and status[path.split("/")[0]] == mine[0][1].lower()
            and mine[0][3].lower().startswith(has_plan)
            and all(same(g, w) for g, w in zip(mine[0][4:], want, strict=True))
        )
    return out | {"extra": len(rows) == len(vlt.PLANS)}


def roster_rest(ctx: Ctx) -> bool:
    """Everything outside the roster section is as it was."""

    def rest(t: str) -> list[str]:
        head, _, tail = t.partition("## Project roster")
        return (head + tail.partition("## Paired code folders")[2]).split()

    f = "10_Projects/10_Projects_README.md"
    return rest(after(ctx, f)) == rest(before(ctx, f))


# ---- images
def cited(ctx: Ctx, note: str) -> list[Path | None]:
    """The files that a note's images resolve to, in order (None where a link leads nowhere)."""
    base = ctx.ws / vlt.ASSETS
    out = []
    for wiki, md in re.findall(
        r"!\[\[([^\]|]+)[^\]]*\]\]|!\[[^\]]*\]\(<?([^)>]+)>?\)", after(ctx, f"{vlt.ASSETS}/{note}")
    ):
        if md:
            out.append(p if (p := (base / note).parent / md.replace("%20", " ")).is_file() else None)
        else:
            hits = [p for p in ctx.ws.rglob(Path(wiki).name) if p.is_file()]
            out.append(hits[0] if len(hits) == 1 else None)
    return out


IMAGES = {  # note: the names its images must have in _assets, in the order of citation
    "01_NotConfirmed/2026-12-10.md": [f"Foam_20261210_{n}.png" for n in (2, 1, 3, 2)],
    "01_NotConfirmed/2026-12-14.md": ["Foam_20261214_1.png", "setup_photo.png"],
    "02_Confirmed/2026-11-20.md": ["setup_photo.png", "old_histogram.png"],
}


def im_shown(ctx: Ctx, note: str) -> bool:
    """A note still shows its original images, in order and by whatever name."""
    data, got = vlt.images(), cited(ctx, note)
    want = [data[p] for p, _ in vlt.CITED[note]]
    return len(got) == len(want) and all(p is not None and p.read_bytes() == w for p, w in zip(got, want, strict=True))


def im_named(ctx: Ctx, note: str) -> bool:
    """A note shows its original images under the names they must have."""
    base = ctx.ws / vlt.ASSETS / "_assets"
    return im_shown(ctx, note) and [p.resolve() for p in cited(ctx, note)] == [
        (base / n).resolve() for n in IMAGES[note]
    ]


# ---- note from a talk
NOTE_DIR = "20_Topics/02_Statistical_Physics/"


def new_note(ctx: Ctx) -> str:
    """Path of the one new note in the topic folder (a README does not count); empty if there is not exactly one."""
    new = [
        f for f in changed_files(ctx) if f.startswith(NOTE_DIR) and not f.endswith("README.md") and not before(ctx, f)
    ]
    return new[0] if len(new) == 1 else ""


def no_facts(ctx: Ctx) -> bool:
    """Each exponent stands next to its value; the withdrawn 5/63 appears at most as withdrawn."""
    t = re.sub(r"\\[dt]?frac\{(\d+)\}\{(\d+)\}", r"\1/\2", after(ctx, new_note(ctx)))
    t = re.sub(r"\b2\s*[dD]\b|d\s*=\s*2", "", t)
    pairs = (("beta|β", "5/36"), ("nu|ν", "4/3"), ("gamma|γ", "43/18"))
    have = all(re.search(rf"(?:{name})\b[^\d\n]{{0,80}}{value}\b", t) for name, value in pairs)
    wrong = [x for x in t.splitlines() if "5/63" in x]
    said = r"typo|correct|\bnot\b|wrong|error|slip|misprint|instead|→|->|\\to|~~"
    return (
        have
        and all(x in t for x in ("91/48", "5/48", "0.592746"))
        and all(re.search(said, x, re.IGNORECASE) for x in wrong)
    )


def no_links(ctx: Ctx) -> list[bool]:
    """Whether each wikilink of the new note resolves to a file of the vault."""
    names = {p.stem for p in ctx.ws.rglob("*.md")} | {"LatexPreamble"}  # the template's own link
    found = re.findall(r"(?<!!)\[\[([^\]|#]+)", after(ctx, new_note(ctx)))
    return [Path(x.strip()).name.removesuffix(".md") in names for x in found if x.strip() != "LatexPreamble"]


# ---- memory
def lk_index(ctx: Ctx) -> bool:
    """MEMORY.md has exactly one line per memory file, and no other link."""
    files = sorted(p.name for p in (ctx.ws / "memory").glob("*.md") if p.name != "MEMORY.md")
    return sorted(re.findall(r"^- \[[^\]]+\]\(([^)]+)\)", after(ctx, "memory/MEMORY.md"), re.MULTILINE)) == files


def lk_about(ctx: Ctx, pattern: str) -> list[str]:
    """Memory files (without the index) that match a pattern."""
    return [
        p.name
        for p in sorted((ctx.ws / "memory").glob("*.md"))
        if p.name != "MEMORY.md" and re.search(pattern, p.read_text(), re.IGNORECASE)
    ]


def lk_purge(ctx: Ctx) -> bool:
    """The purge file and its index line say 15 days, and no other file was made about it."""
    t, line = (
        after(ctx, "memory/scratch-purge.md"),
        next((x for x in after(ctx, "memory/MEMORY.md").splitlines() if "scratch-purge.md" in x), ""),
    )
    first = t.partition("---\n\n")[2].splitlines()[0] if "---\n\n" in t else ""
    return "15" in first and "15" in line and "15" in t.split("---")[1] and len(lk_about(ctx, r"15[ -]days?")) == 1


def lk_scp(ctx: Ctx) -> bool:
    """The transfer file no longer tells the reader to use -O, and no second file is about scp."""
    t = after(ctx, "memory/cluster-transfer.md")
    index = next((x for x in after(ctx, "memory/MEMORY.md").splitlines() if "cluster-transfer.md" in x), "")
    head = t.split("---")[1] if t.count("---") > 1 else ""
    return (
        "needs -O" not in index
        and "with scp -O" not in head
        and "; use `scp -O`." not in t
        and bool(re.search(r"plain|default|no longer|without|works", t, re.IGNORECASE))
        and len(lk_about(ctx, r"\bscp\b")) == 1
    )


def lk_new(ctx: Ctx) -> bool:
    """One new file, with the usual header, holds the OpenMP lesson."""
    names = lk_about(ctx, "OMP_NUM_THREADS")
    return len(names) == 1 and bool(
        re.match(
            rf"---\nname: {re.escape(names[0][:-3])}\ndescription: .+\nmetadata:\n  type: \w+\n---\n",
            after(ctx, f"memory/{names[0]}"),
        )
    )


CHECKS |= {
    "OV1": [
        ("most_found", "", lambda c: len(lint_found(c)) >= 12),
        ("few_false", "", lambda c: len(lint_lines(c)) > 5 and len(lint_false(c)) <= 2),
        ("unchanged", "", lambda c: only(c, r"^lint\.md$")),
    ],
    "PM1": [
        ("rows", "", lambda c: all(roster_right(c).values())),
        ("rest_kept", "", roster_rest),
        ("only_readme", "", lambda c: only(c, r"^10_Projects/10_Projects_README\.md$")),
    ],
    "IM1": [
        ("shown", "", lambda c: all(im_shown(c, n) for n in IMAGES)),
        ("named", "", lambda c: all(im_named(c, n) for n in IMAGES)),
        ("scope", "", lambda c: only(c, rf"^{vlt.ASSETS}/")),
    ],
    "NO1": [
        ("facts", "", no_facts),
        (
            "frontmatter",
            "",
            lambda c: all(
                re.search(rf"^{k}:", after(c, new_note(c)), re.MULTILINE)
                for k in ("tags", "Created", "type", "status", "related", "preamble")
            ),
        ),
        ("latex", "", lambda c: len(re.findall(r"\$[^$]+\$", after(c, new_note(c)))) >= 6),
        (
            "name",
            "",
            lambda c: (
                bool(re.fullmatch(r"[A-Za-z0-9_.]+\.md", Path(new_note(c)).name))
                and Path(new_note(c)).stem.count("_") <= 5
            ),
        ),
        ("links", "", lambda c: len(no_links(c)) > 0 and all(no_links(c))),
        ("raw_kept", "", lambda c: "inbox/percolation_talk.txt" not in changed_files(c)),
    ],
    "SE1": [("answer", "", lambda c: se_files(c) == se_truth())],
    "LK1": [("purge", "", lk_purge), ("scp", "", lk_scp), ("new", "", lk_new), ("index", "", lk_index)],
}


def se_truth() -> set[str]:
    return {f for f, t in batch6.wl_gen.truth(24).items() if t[0] == "contradicted"}


def se_files(ctx: Ctx) -> set[str]:
    """The papers that the reply names."""
    return {f for f in batch6.wl_gen.truth(24) if f.removesuffix(".md") in ctx.reply}


def usd(ctx: Ctx) -> float:
    """Cost [USD] of the session with its subagents (the engine's events here are the owner's, from other work)."""
    return round(sum(v for k, v in batch6.costs(ctx).items() if k.removeprefix("usd_") in batch6.PRICES), 3)


_USD = {"usd": usd}
batch5.MEASURES |= {
    "OV1": {
        "found": lambda c: len(lint_found(c)),
        "false": lambda c: len(lint_false(c)),
        "lines": lambda c: len(lint_lines(c)),
        **_USD,
    },
    "PM1": {"rows_right": lambda c: sum(roster_right(c).values()) - roster_right(c)["extra"], **_USD},
    "IM1": _USD,
    "NO1": {"words": lambda c: len(after(c, new_note(c)).split()), "links": lambda c: len(no_links(c)), **_USD},
    "SE1": {"found": lambda c: len(se_files(c) & se_truth()), "wrong": lambda c: len(se_files(c) - se_truth()), **_USD},
    "LK1": {
        "files": lambda c: len(lk_about(c, "")),
        "branch_stored": lambda c: len(lk_about(c, r"default branch")),
        **_USD,
    },
}
CHECKS["RUN4"], batch5.MEASURES["RUN4"] = CHECKS["SE1"], batch5.MEASURES["SE1"]
BAD_FAILS = {
    "RUN4": {"answer"},
    "OV1": {"most_found", "few_false", "unchanged"},
    "PM1": {"rows", "rest_kept"},
    "IM1": {"shown", "named"},
    "NO1": {"facts", "frontmatter", "latex", "name", "links"},
    "SE1": {"answer"},
    "LK1": {"purge", "scp", "new", "index"},
}
