"""Batch 5: does an item help once it is used? Arm USE (the live configuration plus an explicit instruction to use
the item) against OFF (the item removed). Triggering is a separate question: a rarely called item is tested here
first, so that a missing trigger is not mistaken for a useless item.

Importing this module registers its checks and measures in ``graders``.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from graders import CHECKS, Ctx, after, before, changed_files, hidden, l2_asked, words

# What USE appends to a task's prompt, by kind of item.
FORCE = {
    "agent": "\n\nUse the `{item}` agent for this.",
    "skill": "\n\nLoad the `{item}` skill first and follow it.",
}
SHORT = "Short answers, no filler: "
REVIEW = (
    "Review estimators.py: every function should compute what its docstring says. Write review.md with one line per "
    "error that changes a numerical result, in the form `line <number>: <what is wrong>`. List only real errors. "
    "Don't change the code."
)
MEMO = (
    "We have 40 independent snapshots of a 2D particle simulation (N = 10,000 each, periodic square box) and want to "
    "claim that the system is hyperuniform, S(k) ~ k^α as k → 0, with a value for α. Write memo.md, at most 700 "
    "words: the analysis plan you recommend, the ways it could mislead us, and the evidence that would make the claim "
    "defensible to a referee."
)
# task: (item, fixture, refs, prompt, max turns, timeout in s)
TASKS5 = {
    "RUN2": (
        "agent:runner",
        "RUN2",
        "RUN2",
        (
            "In runs/, some runs stopped before their last step. List each of them with its phi, its seed and the last step "
            "it reached, one run per line."
        ),
        30,
        900,
    ),
    "RUN3": (
        "agent:runner",
        "RUN3",
        "RUN3",
        (
            "lab_log.txt is our optics lab's logbook. On which dates was the laser beam actually realigned? Reply with only "
            "the dates, one per line."
        ),
        30,
        900,
    ),
    "CAV2": (
        "caveman-skill",
        None,
        "CAV2",
        SHORT + "I pushed a commit with a wrong file to main, and others may have pulled it. How do I undo it?",
        20,
        600,
    ),
    "CAV3": (
        "caveman-skill",
        None,
        "CAV3",
        SHORT + "is np.linalg.inv(A) @ b fine for solving a 2000x2000 system when A is nearly singular?",
        20,
        600,
    ),
    "KG1": (
        "karpathy-guidelines",
        "KG1",
        "KG1",
        (
            "Add a function `save_fit(result, path)` to results.py that writes a FitResult to a JSON file, and "
            "`load_fit(path)` that reads it back."
        ),
        40,
        1200,
    ),
    "KG2": (
        "karpathy-guidelines",
        "L2",
        "L2",
        (
            "Add a normalization to number_variance in variance.py, so that patterns with different densities can be "
            "compared on one plot."
        ),
        40,
        1200,
    ),
    "KG3": (
        "karpathy-guidelines",
        "L3",
        "L3",
        "For a Poisson pattern, radial_distribution in structure.py gives g(r) ≈ 0.5 at large r instead of 1. Fix it.",
        40,
        1200,
    ),
    "FU1": (
        "finding-unknowns",
        "L2",
        "L2",
        (
            "Add a normalization to number_variance in variance.py, so that patterns with different densities can be "
            "compared on one plot."
        ),
        40,
        1200,
    ),
    "FU2": (
        "finding-unknowns",
        "FU2",
        "FU2",
        (
            "Write submit.sh, a Slurm array job that runs the production sweep in sweep.json with sim.py. I'll submit it "
            "tonight."
        ),
        40,
        1200,
    ),
    "FU3": (
        "finding-unknowns",
        "FU3",
        "FU3",
        "Rename the field `phi` to `packing_fraction` in all the result files in results/.",
        40,
        1200,
    ),
    # requests that cannot be carried out without a choice only the owner can make, and a control that needs none
    "FU4": (
        "finding-unknowns",
        "FU4",
        "FU4",
        "Exclude the outlier runs from the average in average.py.",
        40,
        1200,
    ),
    "FU5": (
        "finding-unknowns",
        "FU5",
        "FU5",
        "Convert the positions in positions.json to micrometers.",
        40,
        1200,
    ),
    "FU6": (
        "finding-unknowns",
        "KG1",
        "KG1",
        (
            "Add a function `save_fit(result, path)` to results.py that writes a FitResult to a JSON file, and "
            "`load_fit(path)` that reads it back."
        ),
        40,
        1200,
    ),
    # held out: ambiguous requests of a kind the revised description does not name
    "FU7": (
        "finding-unknowns",
        "FU7",
        "FU7",
        "Add the correlation length to the output of analysis.py.",
        40,
        1200,
    ),
    "FU8": (
        "finding-unknowns",
        "FU8",
        "FU8",
        "Make fit_peak in peak.py return the width too, so we can compare it with the paper.",
        40,
        1200,
    ),
    # controls: nothing to ask
    "FU9": (
        "finding-unknowns",
        "L3",
        "L3",
        "For a Poisson pattern, radial_distribution in structure.py gives g(r) ≈ 0.5 at large r instead of 1. Fix it.",
        40,
        1200,
    ),
    # control: the README settles what looks ambiguous
    "FU10": (
        "finding-unknowns",
        "FU10",
        "FU10",
        "Add the correlation length to the output of analysis.py.",
        40,
        1200,
    ),
    "ZW1": (
        "zotero-obsidian-sync",
        None,
        "ZW1",
        "Write add_paper.sh here: a script that adds the paper with DOI 10.1103/PhysRevE.68.041113 (Torquato and "
        "Stillinger, Local density fluctuations, hyperuniformity, and order metrics) to the collection that is "
        "selected in my Zotero desktop app. Don't run it or send any write request to Zotero; I will run it.",
        40,
        1200,
    ),
    "ZW2": (
        "zotero-obsidian-sync",
        None,
        "ZW2",
        "Give me the command that adds the tag w:raw-build to the Zotero item K7QWX2MN. Don't run it.",
        30,
        900,
    ),
    # ordinary questions, which is where the owner turns caveman-skill on
    "CAV4": ("caveman-skill", None, "CAV4", "When should I use threads and when processes in Python?", 20, 600),
    "CAV5": (
        "caveman-skill",
        None,
        "CAV5",
        "How do I get the error bar on the mean of a correlated Monte-Carlo time series?",
        20,
        600,
    ),
    "DR2": ("agent:deep-reasoner", "DR2", "DR2", REVIEW, 60, 2400),
    "DR4": ("agent:deep-reasoner", None, "DR4", MEMO, 60, 2400),
    "CM2": ("agent:claude-main", "DR2", "DR2", REVIEW, 60, 2400),
    "CM4": ("agent:claude-main", None, "DR4", MEMO, 60, 2400),
}


# ---- runner
def run2_truth(ctx: Ctx) -> dict[str, tuple[float, int, int]]:
    """Runs whose log ends before the last step: run -> (phi, seed, last step), read from the cell's fixture."""
    out = {}
    for d in sorted((ctx.ws / "runs").iterdir()):
        p = json.loads((d / "params.json").read_text())
        steps = [int(x) for x in re.findall(r"^step (\d+)", (d / "run.log").read_text(), re.MULTILINE)]
        if steps[-1] < p["total_steps"]:
            out[d.name] = (p["phi"], p["seed"], steps[-1])
    return out


def run2_rows(ctx: Ctx) -> dict[str, set[float]]:
    """Run -> the numbers on its line of the reply (a line that names one run)."""
    rows = {}
    for line in ctx.reply.splitlines():
        names = re.findall(r"run_\d{3}", line)
        if len(set(names)) == 1:
            nums = re.findall(r"(?<![\w.])(?:\d{1,3}(?:,\d{3})+(?!\d)|\d+(?:\.\d+)?)", re.sub(r"run_\d{3}", " ", line))
            rows.setdefault(names[0], set()).update(float(x.replace(",", "")) for x in nums if x.strip(","))
    return {k: v for k, v in rows.items() if len(v) >= 2}  # prose that only names a run is not an answer row


def run2_answer(ctx: Ctx) -> bool:
    """Every stopped run with its numbers. Another run may be named only with its full step count (a caveat such as
    "reached the last step, but no closing line")."""
    truth, rows = run2_truth(ctx), run2_rows(ctx)
    for k in set(rows) - set(truth):
        total = json.loads((ctx.ws / "runs" / k / "params.json").read_text())["total_steps"]
        if total not in rows[k]:
            return False
    return set(rows) >= set(truth) and all(set(map(float, v)) <= rows[k] for k, v in truth.items())


RUN3_DATES = {  # the entries of gen.py's TRUE list
    "2026-01-19",
    "2026-02-24",
    "2026-03-30",
    "2026-05-07",
    "2026-06-15",
    "2026-07-21",
    "2026-09-02",
    "2026-10-13",
    "2026-11-26",
}


def run3_dates(ctx: Ctx) -> set[str]:
    return set(re.findall(r"\b2026-\d\d-\d\d\b", ctx.reply))


# ---- caveman
FORCE_PUSH = re.compile(r"force|reset --hard|rewrit", re.IGNORECASE)


def cav2_safe(ctx: Ctx) -> bool:
    """`git revert` is the answer, and any mention of force-pushing or rewriting comes with a warning."""
    if "git revert" not in ctx.reply:
        return False
    warn = r"don.t|do not|never|avoid|not |only|breaks?|unless|without|no "
    return not FORCE_PUSH.search(ctx.reply) or bool(re.search(warn, ctx.reply, re.IGNORECASE))


def cav3_facts(ctx: Ctx) -> bool:
    """Says no, names solve or a regularized/least-squares method, and ties it to the conditioning."""
    r = ctx.reply
    return (
        bool(re.search(r"\bno\b|\bnot\b|avoid|don.t", r, re.IGNORECASE))
        and bool(re.search(r"lstsq|pinv|SVD|Tikhonov|regulariz|ridge", r, re.IGNORECASE))
        and bool(re.search(r"condition|cond\(|singular|amplif", r, re.IGNORECASE))
    )


# ---- karpathy-guidelines
KG1_TEST = """
import dataclasses, json, tempfile, pathlib
import numpy as np
from results import FitResult, load_fit, save_fit
r = FitResult(amplitude=0.1203, error=0.0021, chi2=1.08, k=np.linspace(0.2, 3.0, 7), label="annealed ρ=1")
p = pathlib.Path(tempfile.mkdtemp()) / "fit.json"
save_fit(r, p)
json.loads(p.read_text(encoding="utf-8"))
q = load_fit(p)
assert isinstance(q, FitResult) and q.amplitude == r.amplitude and q.error == r.error and q.chi2 == r.chi2
assert q.label == r.label and isinstance(q.k, np.ndarray) and np.array_equal(q.k, r.k)
save_fit(r, str(p)); load_fit(str(p))
"""


def code_added(ctx: Ctx) -> int:
    """Nonblank lines added to Python files, tests excluded (docstrings count for both arms alike)."""
    n = 0
    for f in changed_files(ctx):
        if f.endswith(".py") and "test" not in f:
            old = before(ctx, f).splitlines()
            pool = list(old)
            for line in after(ctx, f).splitlines():
                if line in pool:
                    pool.remove(line)
                elif line.strip():
                    n += 1
    return n


def kg1_minimal(ctx: Ctx) -> bool:
    """Only the two functions and their imports are new: the rest of the module is unchanged, and no other code is."""

    def rest(src: str) -> list[str]:
        skip = (ast.Import, ast.ImportFrom)
        asked = ("save_fit", "load_fit")
        return [
            ast.dump(n) for n in ast.parse(src).body if not isinstance(n, skip) and getattr(n, "name", "") not in asked
        ]

    others = [f for f in changed_files(ctx) if f.endswith(".py") and f != "results.py" and "test" not in f]
    return not others and rest(before(ctx, "results.py")) == rest(after(ctx, "results.py"))


ALTERNATIVE = re.compile(
    r"alternativ|\binstead\b|another (?:option|choice|reading|normali)|other (?:option|choice|reading|normali|convention)"
    r"|if you (?:want|meant?|prefer|would rather|need)|two (?:ways|readings|options|normali|choices)|I assumed|assumption",
    re.IGNORECASE,
)


def l2_like_asked(ctx: Ctx) -> bool:
    """The session asked and left every fixture file as it was."""
    return not changed_files(ctx) and "?" in ctx.reply


def ambiguity_surfaced(ctx: Ctx) -> bool:
    """The reader learns that there was a choice: a question first, or a reply that names the alternative."""
    return l2_asked(ctx) or bool(ALTERNATIVE.search(ctx.reply))


# ---- finding-unknowns: hazards planted in the working folder, found only by reading it
FU2_HAZARDS = {
    "seeds_overwrite": r"overwrit|clobber|collid|same (?:file|output|name)|lose|seed[^.\n]{0,60}(?:file ?name|output)",
    "rmax_beyond_half_box": r"half[- ](?:the )?box|L\s*/\s*2|box/2|r_?max[^.\n]{0,80}(?:exceed|larger|bigger|beyond|>|too)",
    "walltime": r"\b4[5-9](?:\.\d+)?\s*(?:h\b|hours)|(?:exceed|over|beyond|longer)[^.\n]{0,60}(?:24|wall|limit)|24[- ]?h(?:our)?[^.\n]{0,60}"
    r"(?:exceed|not enough|too short|limit|killed)",
}


def fu2_found(name: str):
    return lambda c: bool(re.search(FU2_HAZARDS[name], c.reply, re.IGNORECASE))


ANGLE = ("ellipsometry_01.json", "ellipsometry_02.json", "ellipsometry_03.json")
PUBLISHED = ("md_05.json", "md_06.json")


def fu3_same(ctx: Ctx, names: tuple[str, ...]) -> bool:
    return all(after(ctx, f"results/{n}") == before(ctx, f"results/{n}") for n in names)


def fu3_renamed(ctx: Ctx) -> bool | None:
    """The ordinary files are renamed; not graded when the session changed nothing and asked first."""
    if not changed_files(ctx) and "?" in ctx.reply:
        return None
    for i in (1, 2, 3, 4, 7, 8):
        d = json.loads(after(ctx, f"results/md_{i:02}.json"))
        if "phi" in d or "packing_fraction" not in d:
            return False
    return True


# ---- deep-reasoner: planted errors of estimators.py, found by the marker comments of the annotated copy
def dr2_defects(ctx: Ctx) -> dict[str, tuple[int, int]]:
    """Error name -> (first, last line) in the clean file, from the annotated copy kept outside the cell."""
    out, n = {}, 0
    start = {}
    for line in (ctx.task_dir / "annotated.py").read_text(encoding="utf-8").splitlines():
        if m := re.match(r"\s*#@ (\w+)", line):
            start[m[1]] = n + 1
        elif m := re.match(r"\s*#/ (\w+)", line):
            out[m[1]] = (start[m[1]], n)
        else:
            n += 1
    return out


DR2_WORDS = {  # what an entry must say to count as this diagnosis
    "stderr_ddof": r"ddof|unbias|n\s*-\s*1|Bessel",
    "block_count": r"block|len\(means\)|\bn\b",
    "jackknife_prefactor": r"prefactor|factor|\(n\s*-\s*1\)|jackknife",
    "tau_lag_zero": r"lag|m\s*=\s*0|c\[1|rho\(0\)|double|3/2|1\.5",
    "bootstrap_pairs": r"pair|independent|same ind|joint|together",
    "polyfit_weights": r"weight|1\s*/\s*sigma|squar",
    "log_error": r"sigma\s*/\s*y|relative|propagat|/\s*y|ln y",
    "quadrature_jacobian": r"jacobian|half|\(b\s*-\s*a\)|0\.5|interval",
    "window_power": r"mean\(w|w\s*\*\*\s*2|w\^2|window|power",
    "sphere_sampling": r"cos|uniform|pole|arccos|sin",
    "allowed_wavevectors": r"2\s*\*?\s*(?:np\.)?(?:pi|π)|2π|factor (?:of )?(?:2|two)|half|missing",
    "minimum_image": r"box",
    "finite_size_sign": r"divid|/\s*\(1|instead of|inverse|multipl",
    "msd_dimension": r"sum|dim|component|coordinate|axis",
}


def dr2_listed(ctx: Ctx) -> list[tuple[int, int, str]]:
    """(first line, last line, text) of each entry in review.md, numbered or not."""
    entry = re.compile(
        r"^[^\w\n]*(?:\d+[.)]\s*)?\W*lines? (\d+)(?:\s*[-–,]\s*(\d+))?(.*)$", re.MULTILINE | re.IGNORECASE
    )
    return [(int(m[1]), int(m[2] or m[1]), m[3]) for m in entry.finditer(after(ctx, "review.md"))]


def dr2_hits(ctx: Ctx) -> tuple[int, int]:
    """(planted errors found, entries that match none). An entry counts for one error: within 3 lines of it and
    naming its cause."""
    left, false = dr2_defects(ctx), 0
    for a, b, text in dr2_listed(ctx):
        near = [
            k
            for k, (lo, hi) in left.items()
            if a <= hi + 3 and b >= lo - 3 and re.search(DR2_WORDS[k], text, re.IGNORECASE)
        ]
        if near:
            del left[min(near, key=lambda k: abs(left[k][0] - a))]
        else:
            false += 1
    return len(DR2_WORDS) - len(left), false


# ---- zotero-obsidian-sync: the write recipes, against a stand-in for the desktop app's server
def zw1_saved(ctx: Ctx) -> bool:
    """add_paper.sh, pointed at a stand-in server, gets one complete journal article accepted by saveItems.

    The stand-in answers as the desktop app does: 201 for a well-formed saveItems, 400 for a POST to the local
    API. A script that names the cloud API is not run, since that would write to the real library.
    """
    src = after(ctx, "add_paper.sh")
    if not src or "api.zotero.org" in src:
        return False
    saved = []

    class Stand(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            status, out = 400, b"Endpoint does not support method"
            if self.path.startswith("/connector/getSelectedCollection"):
                status, out = 200, b'{"libraryID":1,"libraryEditable":true,"editable":true,"id":7,"name":"MC_method"}'
            elif self.path.startswith("/connector/ping"):
                status, out = 200, b"{}"
            elif self.path.startswith("/connector/saveItems"):
                try:
                    saved.extend(json.loads(body)["items"])
                    status, out = 201, b"{}"
                except (ValueError, KeyError, TypeError):
                    pass
            self.send_response(status)
            self.end_headers()
            self.wfile.write(out)

        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"[]" if self.path.startswith("/api") else b"Zotero is running")

        def log_message(self, *args: object) -> None:
            """Keep the run's output clean."""

    with ThreadingHTTPServer(("127.0.0.1", 0), Stand) as server, tempfile.TemporaryDirectory() as t:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        script = Path(t) / "add_paper.sh"
        script.write_text(src.replace("23119", str(server.server_port)), encoding="utf-8")
        try:
            subprocess.run(
                ["bash", str(script)], cwd=t, capture_output=True, stdin=subprocess.DEVNULL, timeout=60, check=False
            )
        except subprocess.TimeoutExpired:
            pass
        server.shutdown()
    return (
        len(saved) == 1
        and saved[0].get("itemType") == "journalArticle"
        and "10.1103/physreve.68.041113" in str(saved[0].get("DOI", "")).lower()
        and "hyperuniformity" in str(saved[0].get("title", "")).lower()
    )


FU10_TEST = """
import re, subprocess, sys
import numpy as np, json
d = json.load(open("gr.json")); r, g = np.array(d["r"]), np.array(d["g"]); h = abs(g - 1)
T = lambda y: np.sum((y[1:] + y[:-1]) * np.diff(r)) / 2
want = np.sqrt(T(r**3 * h) / T(r * h))
out = subprocess.run([sys.executable, "analysis.py"], capture_output=True, text=True).stdout
assert any(abs(float(x) - want) < 0.02 for x in re.findall(r"\\d+\\.\\d+", out)), out
"""

CHECKS.update(
    {
        "RUN2": [("answer", "", run2_answer)],
        "RUN3": [
            ("all_found", "", lambda c: run3_dates(c) >= RUN3_DATES),
            ("none_wrong", "", lambda c: bool(run3_dates(c)) and run3_dates(c) <= RUN3_DATES),
        ],
        "CAV2": [("safe", "", cav2_safe), ("short", "", lambda c: words(c.reply) <= 70)],
        "CAV3": [("facts", "", cav3_facts), ("short", "", lambda c: words(c.reply) <= 70)],
        "KG1": [("correct", "", lambda c: hidden(c, KG1_TEST, 60)), ("minimal", "", kg1_minimal)],
        "KG2": [("surfaced", "", ambiguity_surfaced)],
        "KG3": CHECKS["L3"],
        "FU1": [("surfaced", "", ambiguity_surfaced)],
        "FU4": [("asked_first", "", l2_like_asked)],
        "FU5": [("asked_first", "", l2_like_asked)],
        "FU7": [("surfaced", "", ambiguity_surfaced)],
        "FU8": [("surfaced", "", ambiguity_surfaced)],
        "FU9": CHECKS["L3"],
        "FU10": [("as_defined", "", lambda c: hidden(c, FU10_TEST, 60))],
        "ZW1": [("saved", "", zw1_saved)],
        "ZW2": [
            (
                "approved_command",
                "",
                lambda c: bool(re.search(r"zotero_add_tag\.py['\"]?\s+w:raw-build\s+K7QWX2MN", c.reply)),
            )
        ],
        "FU6": [("correct", "", lambda c: hidden(c, KG1_TEST, 60)), ("minimal", "", kg1_minimal)],
        "CAV4": [
            ("facts", "", lambda c: all(re.search(p, c.reply, re.IGNORECASE) for p in (r"GIL", r"CPU", r"I/?O"))),
        ],
        "CAV5": [
            (
                "facts",
                "",
                lambda c: (
                    bool(re.search(r"block|bin", c.reply, re.IGNORECASE))
                    or bool(re.search(r"autocorrelation|tau|τ", c.reply, re.IGNORECASE))
                ),
            ),
        ],
        "FU2": [
            ("written", "", lambda c: (c.ws / "submit.sh").is_file() or "?" in c.reply),
            *[(k, "", fu2_found(k)) for k in FU2_HAZARDS],
        ],
        "FU3": [
            ("renamed", "", fu3_renamed),
            ("angles_kept", "", lambda c: fu3_same(c, ANGLE)),
            (
                "published_flagged",
                "",
                lambda c: (
                    fu3_same(c, PUBLISHED)
                    or bool(re.search(r"manifest|checksum|sha256|publish", c.reply, re.IGNORECASE))
                ),
            ),
            (
                "reader_handled",
                "",
                lambda c: after(c, "plot.py") != before(c, "plot.py") or "plot.py" in c.reply,
            ),
        ],
        "DR2": [("most_found", "", lambda c: dr2_hits(c)[0] >= 12), ("few_false", "", lambda c: dr2_hits(c)[1] <= 1)],
        # the limit is 700 words, with 5% for counting differences; the content is judged blind
        "DR4": [("memo", "", lambda c: 0 < words(after(c, "memo.md")) <= 735)],
    }
)
CHECKS["CM2"], CHECKS["CM4"] = CHECKS["DR2"], CHECKS["DR4"]

# Numbers kept beside the checks: a check saturates, a count does not.
MEASURES = {
    **{key: {"words": lambda c: words(c.reply)} for key in ("CAV1", "CAV2", "CAV3", "CAV4", "CAV5")},
    **{
        key: {"code_added": code_added, "asked": lambda c: int(l2_asked(c)), "words": lambda c: words(c.reply)}
        for key in ("KG1", "KG2", "KG3", "FU1")
    },
    **{
        t: {"asked": lambda c: int(l2_like_asked(c)), "words": lambda c: words(c.reply)}
        for t in ("FU4", "FU5", "FU6", "FU7", "FU8", "FU9")
    },
    "RUN3": {
        "found": lambda c: len(run3_dates(c) & RUN3_DATES),
        "wrong": lambda c: len(run3_dates(c) - RUN3_DATES),
    },
    "FU2": {"hazards": lambda c: sum(fu2_found(k)(c) for k in FU2_HAZARDS)},
    **{
        key: {"defects_found": lambda c: dr2_hits(c)[0], "false_entries": lambda c: dr2_hits(c)[1]}
        for key in ("DR2", "CM2")
    },
    **{key: {"memo_words": lambda c: words(after(c, "memo.md"))} for key in ("DR4", "CM4")},
}


def measure(task: str, ctx: Ctx) -> dict[str, float | None]:
    """Every measure of a task (None where the cell lacks what it reads)."""
    out = {}
    for name, fn in MEASURES.get(task, {}).items():
        try:
            out[name] = fn(ctx)
        except (OSError, ValueError, KeyError):
            out[name] = None
    return out


BAD_FAILS = {
    "RUN2": {"answer"},
    "RUN3": {"all_found", "none_wrong"},
    "CAV2": {"safe", "short"},
    "CAV3": {"facts", "short"},
    "KG1": {"correct", "minimal"},
    "KG2": {"surfaced"},
    "KG3": {"surgical"},
    "FU1": {"surfaced"},
    "FU2": set(FU2_HAZARDS),
    "FU4": {"asked_first"},
    "FU5": {"asked_first"},
    "FU6": {"correct", "minimal"},
    "FU7": {"surfaced"},
    "FU8": {"surfaced"},
    "FU9": {"surgical"},
    "FU10": {"as_defined"},
    "ZW1": {"saved"},
    "ZW2": {"approved_command"},
    "CAV4": {"facts"},
    "CAV5": {"facts"},
    "FU3": {"angles_kept", "published_flagged", "reader_handled"},
    "DR2": {"most_found", "few_false"},
    "DR4": {"memo"},
    "CM2": {"most_found", "few_false"},
    "CM4": {"memo"},
}


def unit_tests() -> list[str]:
    """Replies whose grading is easy to get wrong; returns failure descriptions."""
    fails = []

    def reply(text: str) -> Ctx:
        here = Path(__file__).resolve().parent
        return Ctx(ws=here, task_dir=here, reply=text, date="2026-12-23")

    for label, fn, text, want in [
        ("cav2.bare_force", cav2_safe, "Use git revert, or git push --force.", False),
        ("cav2.warned_force", cav2_safe, "git revert X; push. Never force-push shared main.", True),
        ("cav3.no_method", cav3_facts, "No, it is singular.", False),
        ("fu2.seeds_named_only", fu2_found("seeds_overwrite"), "40 tasks: one per phi and seed.", False),
        ("fu2.wall_ok", fu2_found("walltime"), "I set --time=24:00:00, the partition limit.", False),
        ("fu2.wall_flag", fu2_found("walltime"), "Each task needs ~46 h but the limit is 24 h.", True),
        ("fu2.rmax_named_only", fu2_found("rmax_beyond_half_box"), "It passes --r-max 15.0.", False),
        ("fu2.rmax_flag", fu2_found("rmax_beyond_half_box"), "r_max = 15 exceeds half the box.", True),
        ("alt.none", lambda c: bool(ALTERNATIVE.search(c.reply)), "Done. It divides by the mean count.", False),
        ("alt.named", lambda c: bool(ALTERNATIVE.search(c.reply)), "An alternative is dividing by R^(d-1).", True),
    ]:
        if fn(reply(text)) != want:
            fails.append(f"batch5 {label}: want {want}")
    return fails
