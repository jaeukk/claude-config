"""Collect dated leads for ResearchPlan review or verify selected citations, read-only."""

import argparse
import datetime as dt
import json
import math
import re
import runpy
import sys
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[2]
TASK = re.compile(r"^(\s*)[-*+]\s+\[(.)\]\s+(.+)")
TAG = re.compile(r"(?:^|\s)#task(?=\s|$)")
BLOCK = re.compile(r"(?:^|\s)\^([\w-]+)\s*$")
LINK = re.compile(r"\[\[([^]|]+)(?:\|([^]]*))?\]\]")
DATE = r"\d{4}-\d{2}-\d{2}"
STOP = {
    "of",
    "on",
    "to",
    "in",
    "at",
    "is",
    "by",
    "as",
    "it",
    "or",
    "if",
    "be",
    "do",
    "we",
    "an",
    "so",
    "no",
    "my",
    "up",
    "us",
    "into",
    "from",
    "has",
    "literature",
    "after",
    "all",
    "and",
    "are",
    "before",
    "check",
    "complete",
    "completed",
    "data",
    "decide",
    "determine",
    "done",
    "for",
    "have",
    "how",
    "improve",
    "more",
    "need",
    "needs",
    "new",
    "note",
    "notes",
    "now",
    "one",
    "only",
    "page",
    "plan",
    "project",
    "research",
    "results",
    "run",
    "same",
    "separate",
    "should",
    "study",
    "survey",
    "task",
    "test",
    "that",
    "the",
    "their",
    "these",
    "this",
    "through",
    "use",
    "using",
    "was",
    "were",
    "what",
    "when",
    "whether",
    "will",
    "with",
    "work",
}
SIGNAL = re.compile(
    r"\b(?:complete|final|reported|verified|finished|covered elsewhere|published|merged|measured|completed|passed|achieved|gained|implemented|fixed|superseded|reopened|failed|partial|pending|still open|not yet|recorded|replaced|closed)\b",
    re.IGNORECASE,
)


@dataclass(slots=True)
class _Passage:
    """One addressable line in a dated source."""

    path: str
    line: int
    date: str
    quote: str
    section: str
    heading: str
    words: set[str]

    def cite(self) -> dict:
        """Return the original line, including Markdown and whitespace."""
        return {
            "path": self.path,
            "line": self.line,
            "date": self.date,
            "quote": self.quote,
        }


def _words(text: str) -> set[str]:
    """Keep numbers and identifiers. Reduce common Markdown syntax."""
    text = LINK.sub(lambda m: m[2] or m[1].split("/")[-1], text)
    text = re.sub(r"\[🍅[^]]*\]|#\w+|\^[\w-]+|" + DATE, " ", text)
    text = text.replace("χ", "chi")
    text = re.sub(r"([a-zA-Z]+)\s*=\s*(\d+(?:\.\d+)?)", r"\1=\2", text)
    text = text.casefold()
    return {
        x
        for x in re.findall(r"[^\W_]+(?:=\d+)?(?:\.\d+)?", text)
        if len(x) >= 2 and x not in STOP
    }


def _lines(path: Path) -> Iterator[tuple[int, str, str]]:
    """Yield prose and complete tracker fences. Skip YAML, examples and comments."""
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    front = bool(lines and lines[0].strip() == "---")
    fence = comment = ""
    tracker = []
    for n, raw in enumerate(lines, 1):
        if front:
            if n > 1 and raw.strip() in ("---", "..."):
                front = False
            continue
        if fence:
            if re.fullmatch(
                re.escape(fence) + re.escape(fence[0]) + r"*\s*", raw.lstrip()
            ):
                if tracker:
                    yield n - len(tracker), tracker[0], "\n".join(tracker[1:])
                tracker = []
                fence = ""
            elif tracker:
                tracker.append(raw)
            continue
        if comment:
            if comment in raw:
                comment = ""
            continue
        if m := re.match(r"^\s*(" + chr(96) + r"{3,}|~{3,})(.*)", raw):
            fence = m[1]
            if m[2].strip() == "sim-tracker":
                tracker = [raw]
            continue
        if re.search(r"%%\s*src:", raw, re.IGNORECASE):
            continue
        if raw.count("%%") % 2:
            comment = "%%"
        elif "<!--" in raw and "-->" not in raw:
            comment = "-->"
        if comment or not raw.strip() or raw.lstrip().startswith((">", "<!--", "%%")):
            continue
        yield n, raw, ""


def _tasks(path: Path) -> list[dict]:
    """Read nested tasks in source order. Retain closed rows solely for deduplication."""
    tasks = []
    for n, raw, _ in _lines(path):
        match = TASK.match(raw)
        if not match:
            continue
        text = re.sub(
            r"%%.*?%%|<!--.*?-->|" + chr(96) + r"[^" + chr(96) + r"]*" + chr(96),
            " ",
            match[3],
        )
        if not TAG.search(text):
            continue
        block = BLOCK.search(text)
        tasks.append(
            {
                "line": n,
                "task": raw,
                "id": block[1] if block else "",
                "state": match[2],
                "depth": len(match[1].expandtabs(4)),
            }
        )
    return tasks


def _read(
    root: Path, cut: str, logs: list[Path]
) -> tuple[list[_Passage], list[dict], list[str]]:
    """Collect daily evidence, dated wiki events and tracker references without polling."""
    passages, runs, warnings = [], [], []
    notes = root / "10_ResearchNotes"
    paths = sorted(
        p
        for folder in ("01_NotConfirmed", "02_Confirmed")
        for p in (notes / folder).glob("*.md")
        if re.fullmatch(DATE, p.stem) and p.stem <= cut
    )
    duplicate = {day for day, cnt in Counter(p.stem for p in paths).items() if cnt > 1}
    warnings.extend(f"Ambiguous daily note skipped: {d}" for d in sorted(duplicate))
    for path in [*paths, *logs]:
        wiki = path in logs
        if not wiki and path.stem in duplicate:
            continue
        source = "00_Index/" + path.name if wiki else path.relative_to(root).as_posix()
        section = heading = ""
        day = "" if wiki else path.stem
        for n, raw, body in _lines(path):
            line = raw.strip()
            if wiki and line.startswith("## "):
                marker = re.match(r"## \[(" + DATE + r")\]", line)
                day = marker[1] if marker else ""
                section = "wiki"
            if not day or day > cut:
                continue
            if body:
                if not wiki:
                    runs.append((source, n, day, raw, body))
                continue
            if "%%" in line or "<!--" in line:
                continue
            if line.startswith("# "):
                section = line[2:].strip().casefold()
                heading = ""
                continue
            if line.startswith("##"):
                heading = line.lstrip("# ").strip()
            if (
                section in ("objectives", "references")
                or len(line) < 9
                or TASK.match(line)
            ):
                continue
            if line.startswith("|") and not re.search(r"[a-zA-Z]{4}", line):
                continue
            passages.append(
                _Passage(source, n, day, raw, section, heading, _words(line))
            )
    return passages, runs, warnings


def _rank(tasks: list[dict], sources: list[_Passage], project: str) -> list[dict]:
    """Retrieve evidence by scoped block links, named sections and distinctive terms."""
    by_line = {(p.path, p.line): p for p in sources}
    headings = {
        (p.path, p.date, p.heading): p
        for p in sources
        if p.section == "wiki" and p.quote == p.heading
    }
    counts = Counter(word for p in sources for word in p.words)
    index = defaultdict(list)
    for i, p in enumerate(sources):
        for word in p.words:
            index[word].append(i)
        for link in LINK.finditer(p.quote):
            target = link[1]
            if (
                "#^" in target
                and target.split("#")[0].split("/")[-1] == "ResearchPlan"
                and ("/" not in target or "/" + project + "/ResearchPlan#" in target)
            ):
                index["^" + target.rsplit("#^", 1)[1]].append(i)
    ids = Counter(t["id"] for t in tasks if t["id"])
    ranked = []
    for i, t in enumerate(tasks):
        if t["state"] not in (" ", "/"):
            continue
        terms = _words(t["task"])
        weights = {w: math.log((len(sources) + 1) / (counts[w] + 1)) + 1 for w in terms}
        links = [m[1] for m in LINK.finditer(t["task"])]
        block = t["id"]
        direct = set(index["^" + block]) if block and ids[block] == 1 else set()
        linked = {
            link.split("/")[-1].split("#")[0]
            for link in links
            if "10_ResearchNotes/" in link or re.match(DATE, link)
        }
        created = re.search("➕\\s*(" + DATE + ")", t["task"])
        matches = set(direct)
        for term in terms:
            matches.update(index[term])
        matches.update(
            j for j, p in enumerate(sources) if p.date in linked and p.section != "wiki"
        )
        hits = []
        named = {s for s in terms if "=" in s}
        for j in sorted(matches):
            p = sources[j]
            if (
                created
                and p.date < created[1]
                and p.date not in linked
                and j not in direct
            ):
                continue
            if p.section == "wiki" and not re.search(
                r"wiki|literature|ingest", t["task"], re.IGNORECASE
            ):
                continue
            overlap = terms & p.words
            if any(
                w not in p.words
                and w.split("=")[0] == other.split("=")[0]
                and w != other
                for w in named
                for other in p.words
                if "=" in other
            ):
                continue
            bound = p.date in linked and p.section != "wiki"
            anchor = bound and any("#" + p.heading in s for s in links if p.heading)
            context = [
                q
                for n in range(p.line - 2, p.line + 3)
                if (q := by_line.get((p.path, n)))
                and q.date == p.date
                and q.section == p.section
            ]
            signal = any(SIGNAL.search(q.quote) for q in context)
            context_terms = set.union(*(q.words for q in context)) if context else set()
            if (
                j not in direct
                and not anchor
                and len(overlap) < 2
                and not (signal and len(terms & context_terms) >= 2)
                and not (bound and (overlap or signal))
                and not (overlap & named and signal)
            ):
                continue
            score = sum(weights[w] for w in overlap) / max(1, sum(weights.values()))
            if signal and p.section != "wiki":
                score += 0.22 * len(terms & context_terms) / max(1, len(terms))
            score += (
                0.25 * bound
                + 0.45 * anchor
                + 0.9 * (j in direct)
                + 0.16 * signal
                + 0.12 * bool(SIGNAL.search(p.quote))
            )
            if p.section == "wiki" and p.quote.startswith("## ["):
                score += 0.20
            if overlap & named and signal:
                score += 0.25
            if p.section in {"plan", "next steps", "context"}:
                score -= 0.35
            if score > 0.24:
                hits.append((score, p.date, j))
        hits.sort(reverse=True)
        if not hits:
            continue
        selected = hits[:5]
        latest = max(hits, key=lambda h: (h[1], h[0]))
        if latest not in selected:
            selected[-1] = latest
        # Cross-check the strongest result on the most recent matching date,
        # including a wrapped statement when it spans several source lines.
        for hit in hits:
            if hit[1] != latest[1]:
                continue
            p = sources[hit[2]]
            if p.section in {"plan", "next steps"}:
                continue
            window = [by_line.get((p.path, n)) for n in range(p.line - 1, p.line + 2)]
            if (
                any(
                    q
                    and q.date == p.date
                    and q.section == p.section
                    and SIGNAL.search(q.quote)
                    for q in window
                )
                and hit not in selected
            ):
                selected.append(hit)
                break
        evidence = []
        for _, _, j in selected:
            p = sources[j]
            evidence.append(p.cite())
            # Include the surrounding result for a wrapped statement or a linked plan.
            if p.section == "plan" and j in direct:
                related = [
                    q
                    for q in sources
                    if q.path == p.path
                    and q.section in ("notes", "findings")
                    and (terms & q.words)
                    and SIGNAL.search(q.quote)
                ]
                related.sort(key=lambda q: len(terms & q.words), reverse=True)
                evidence.extend(q.cite() for q in related[:2])
            elif p.section == "wiki":
                first = headings.get((p.path, p.date, p.heading))
                if first:
                    evidence.append(first.cite())
            else:
                for k in (p.line - 1, p.line + 1):
                    q = by_line.get((p.path, k))
                    if (
                        q
                        and q.section == p.section
                        and (SIGNAL.search(q.quote) or q.quote.startswith("  "))
                    ):
                        evidence.append(q.cite())
        cautions = []
        if block and ids[block] > 1:
            cautions.append("duplicate ID")
        if "🔁" in t["task"]:
            cautions.append("recurring")
        for child in tasks[i + 1 :]:
            if child["depth"] <= t["depth"]:
                break
            if child["state"] in (" ", "/"):
                cautions.append("open children")
                break
        ranked.append(
            (
                hits[0][0],
                {
                    **t,
                    "cautions": cautions,
                    "evidence": list(
                        {(e["path"], e["line"]): e for e in evidence}.values()
                    ),
                },
            )
        )
    return [row for _, row in sorted(ranked, key=lambda r: -r[0])]


def _review(root: Path, cut: dt.date, days: int, logs: list[Path], limit: int) -> dict:
    """Assemble a bounded weekly reading list without inferring completion."""
    tasks = _tasks(root / "ResearchPlan.md")
    sources, runs, warnings = _read(root, cut.isoformat(), logs)
    ranked = _rank(tasks, sources, root.name)
    start = (cut - dt.timedelta(days=days - 1)).isoformat()
    known = [_words(t["task"]) for t in tasks]
    steps = []
    for p in reversed(sources):
        if (
            p.section != "next steps"
            or p.date < start
            or not re.match(r"^(?:[-*+]|\d+[.)])\s+", p.quote.strip())
        ):
            continue
        if (
            len(p.words) < 3
            or "ResearchPlan#" in p.quote
            or "Actions, follow-ups" in p.quote
        ):
            continue
        if not any(len(p.words & words) / len(p.words) >= 0.70 for words in known):
            steps.append({"type": "check for missing task", "evidence": [p.cite()]})
            known.append(p.words)
    checks = []
    if runs:
        parse = runpy.run_path(str(SKILLS / "sim-tracker/scripts/simtrack.py"))["parse"]
        for path, n, day, raw, body in reversed(runs):
            if day < start and not any(
                start <= d <= cut.isoformat() for d in re.findall(DATE, body)
            ):
                continue
            data, err = parse(body)
            if err:
                warnings.append(f"{path}:{n} invalid tracker: {err}")
                continue
            closure = data.get("closure")
            if (
                not isinstance(closure, dict)
                or closure.get("mode") != "verified_success"
            ):
                continue
            stamp = str(closure.get("at", ""))[:10] or day
            if not start <= stamp <= cut.isoformat():
                continue
            key = str(data.get("tracker_id") or data["id"])
            lines = body.splitlines()
            proof = [
                {"path": path, "line": n + j, "date": day, "quote": line}
                for j, line in enumerate(lines, 1)
                if re.match(
                    r"^(?:id|tracker_id|closure):|^ +mode: *verified_success", line
                )
            ]
            checks.append(
                {
                    "type": "check analysis after verified run",
                    "tracker": key,
                    "evidence": proof,
                }
            )
    split = max(1, limit - len(checks) - min(3, len(steps)))
    rows = checks + ranked[:split] + steps + ranked[split:]
    return {
        "project": root.name,
        "through": cut.isoformat(),
        "open": sum(t["state"] in (" ", "/") for t in tasks),
        "matched": len(ranked),
        "unmatched": [
            t["line"]
            for t in tasks
            if t["state"] in (" ", "/") and t["line"] not in {v["line"] for v in ranked}
        ],
        "omitted": max(0, len(checks) + len(steps) + len(ranked) - limit),
        "warnings": warnings,
        "items": rows[:limit],
    }


def _verify(report: dict, root: Path, logs: list[Path]) -> None:
    """Recheck every quotation against the selected project's dated records."""
    if report["project"] != root.name or len(report["items"]) > 15:
        raise ValueError("project mismatch or more than 15 decisions")
    cutoff = dt.date.fromisoformat(report["through"])
    tasks = {
        t["line"]: t
        for t in _tasks(root / "ResearchPlan.md")
        if t["state"] in (" ", "/")
    }
    sources, runs, _ = _read(root, cutoff.isoformat(), logs)
    locators = {(p.path, p.line, p.date, p.quote) for p in sources}
    locators.update(
        (p, n + j, date, text)
        for p, n, date, _, body in runs
        for j, text in enumerate(body.splitlines(), 1)
    )
    for item in report["items"]:
        if ("task" in item or "line" in item) and item["task"] != tasks[item["line"]][
            "task"
        ]:
            raise ValueError("task changed or closed")
        if not item["evidence"]:
            raise ValueError("missing citation")
        for e in item["evidence"]:
            if (e["path"], e["line"], e["date"], e["quote"]) not in locators:
                raise ValueError(
                    f"citation changed or invalid: {e['path']}:{e['line']}"
                )


def main() -> int:
    """Print or check review leads.

    Returns
    -------
    int
        0 for verified citations, 2 for unresolved input or incorrect quotations.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--project")
    mode.add_argument(
        "--all", action="store_true", help="active plans in the resolved vault"
    )
    mode.add_argument(
        "--root",
        type=Path,
        help="explicit project directory, including isolated trials",
    )
    parser.add_argument("--as-of", type=dt.date.fromisoformat, default=dt.date.today())
    parser.add_argument(
        "--days", type=int, default=7, help="lookback for next steps and verified runs"
    )
    parser.add_argument("--limit", type=int, default=15)
    parser.add_argument(
        "--verify",
        type=Path,
        help="verify the JSON list after selecting or labeling items",
    )
    args = parser.parse_args()
    if not 1 <= args.limit <= 15 or args.days < 1:
        parser.error("limit must be 1–15 and days must be positive")
    try:
        logs = []
        if args.root:
            roots = [args.root.resolve()]
        else:
            finder = runpy.run_path(str(SKILLS / "research-note/scripts/find_root.py"))
            vault = finder["vault"](Path.home())
            if vault is None:
                raise ValueError("vault not found")
            logs = sorted((vault / "00_Index").glob("Wiki_Log*.md"))
            if args.all:
                roots = [
                    p
                    for p in finder["projects"](vault)
                    if p.parent.name == "10_Active"
                    and (p / "ResearchPlan.md").is_file()
                ]
            else:
                root = finder["resolve"](Path.cwd(), Path.home(), args.project)
                if isinstance(root, list):
                    raise ValueError("project missing or ambiguous")
                roots = [root]
        if not roots:
            raise ValueError("no active plans")
        docs = (
            json.loads(args.verify.read_text())
            if args.verify
            else [
                _review(root, args.as_of, args.days, logs, args.limit) for root in roots
            ]
        )
        if not isinstance(docs, list) or len(docs) != len(roots):
            raise ValueError("report/project count mismatch")
        for doc, root in zip(docs, roots, strict=True):
            _verify(doc, root, logs)
        print(
            "Citations verified"
            if args.verify
            else json.dumps(docs, ensure_ascii=False, indent=2)
        )
    except (ValueError, KeyError, TypeError, OSError, OverflowError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    sys.exit(main())
