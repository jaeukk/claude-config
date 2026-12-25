"""Deterministic graders for skillbench tasks.

Each check is ``(name, rule, fn)``: ``rule`` is a phrase that must appear in one of the rule
files (RULE_FILES), so a check cannot outlive the rule it enforces; ``fn(ctx)`` returns True
(pass), False (fail) or None (not applicable). Standard library plus ``uvx ruff`` only; hidden
tests run the agent's code in a subprocess with a timeout.
"""

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent  # the configuration repo (worktree)
RULE_FILES = [
    ROOT / "skillbench/candidates/python-core.md",
    ROOT / "skills/python-guidelines/SKILL.md",
    ROOT / "research-conventions.md",
    ROOT / "skills/research-note/SKILL.md",
    ROOT / "skills/cpp-guidelines/SKILL.md",
    ROOT / "skills/sim-tracker/SKILL.md",
    ROOT / "skills/sim-update/SKILL.md",
    ROOT / "skills/organizer/SKILL.md",
    ROOT / "skills/caveman-skill/SKILL.md",
    ROOT / "skills/prepare-arxiv-submission/SKILL.md",
    ROOT / "skills/manuscript/SKILL.md",
    ROOT / "skills/md-report/SKILL.md",
    ROOT / "skills/multiagent/SKILL.md",
    ROOT / "CLAUDE.md",
]
CHECK_NOTE = ROOT / "skills/research-note/scripts/check_note.py"
LEGACY_OK = {"default_rng", "Generator", "SeedSequence", "PCG64", "PCG64DXSM", "Philox", "SFC64", "BitGenerator"}


@dataclass
class Ctx:
    """What a grader sees of one cell.

    Parameters
    ----------
    ws : Path
        The agent's working folder, a git repository whose HEAD is the untouched fixture.
    task_dir : Path
        The task's fixture folder (for untouched reference copies).
    reply : str
        The agent's final reply text.
    date : str
        The run date, YYYY-MM-DD (the research note the agent should write).
    vault : Path or None
        The fixture vault, for note tasks.
    base_rev : str
        The git revision of the untouched fixture in ``ws`` (recorded at setup; the agent may commit).
    turn : dict or None
        What the transcript shows: ``skills``, the skills the session and its subagents loaded (a Skill call or
        a read of a skill's SKILL.md). None when there is no transcript.
    """

    ws: Path
    task_dir: Path
    reply: str
    date: str
    vault: Path | None = None
    base_rev: str = "HEAD"
    turn: dict | None = None


# ---------------------------------------------------------------- helpers


def before(ctx: Ctx, rel: str) -> str:
    """Fixture content of a file (the recorded fixture revision); empty if it did not exist."""
    r = subprocess.run(
        ["git", "-C", str(ctx.ws), "show", f"{ctx.base_rev}:{rel}"], check=False, capture_output=True, text=True
    )
    return r.stdout if r.returncode == 0 else ""


def after(ctx: Ctx, rel: str) -> str:
    """Current content of a file in the working folder; empty if absent."""
    p = ctx.ws / rel
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def funcs(src: str) -> dict[str, ast.FunctionDef]:
    """Public functions and methods of a module by name; empty when the source does not parse."""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return {}
    return {
        n.name: n
        for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not n.name.startswith("_")
    }


def new_funcs(ctx: Ctx, rel: str) -> list[ast.FunctionDef]:
    """Public functions present now but absent from the fixture."""
    old = funcs(before(ctx, rel))
    return [f for name, f in funcs(after(ctx, rel)).items() if name not in old]


def params(fn: ast.FunctionDef) -> list[ast.arg]:
    """Parameters other than self and cls."""
    a = fn.args
    return [p for p in a.posonlyargs + a.args + a.kwonlyargs if p.arg not in {"self", "cls"}]


def returns_value(fn: ast.FunctionDef) -> bool:
    """Whether the function returns or yields a value."""
    return any(
        isinstance(n, (ast.Yield, ast.YieldFrom)) or (isinstance(n, ast.Return) and n.value is not None)
        for n in ast.walk(fn)
    )


def section(doc: str, name: str) -> str | None:
    """Body of a NumPy docstring section (heading plus dashes), or None if absent."""
    m = re.search(
        rf"^[ \t]*{name}[ \t]*\n[ \t]*-{{3,}}[ \t]*\n(.*?)(?=^[ \t]*\w[\w ]*\n[ \t]*-{{3,}}|\Z)",
        doc,
        re.MULTILINE | re.DOTALL,
    )
    return m.group(1) if m else None


def numpy_doc(fn: ast.FunctionDef) -> bool:
    """NumPy-style docstring: Parameters section if it takes parameters, Returns/Yields if it returns."""
    doc = ast.get_docstring(fn) or ""
    if not doc:
        return False
    if params(fn) and section(doc, "Parameters") is None:
        return False
    return not returns_value(fn) or section(doc, "Returns") is not None or section(doc, "Yields") is not None


UNIT = re.compile(
    r"\[[^\]\n]+\]|\b(?:units?|unitless|dimensionless|normali[sz]ed|meters?|metres?|nm|cm|mm|µm|um|"
    r"seconds?|kelvin|joules?|eV|Hz|radians?|degrees?|kg|grams?)\b|\b(?:box|lattice|reduced) units\b|1/\w+",
    re.IGNORECASE,
)


def doc_units(fn: ast.FunctionDef) -> bool:
    """A Parameters or Returns description states a unit (the ``name : type`` header lines do not count).

    A function without parameters or a return value has nothing to state units for and passes.
    """
    if not params(fn) and not returns_value(fn):
        return True
    doc = ast.get_docstring(fn) or ""
    lines = ((section(doc, "Parameters") or "") + (section(doc, "Returns") or "")).splitlines()
    indent = min((len(x) - len(x.lstrip()) for x in lines if x.strip()), default=0)
    desc = "\n".join(x for x in lines if x.strip() and len(x) - len(x.lstrip()) > indent)
    return bool(UNIT.search(desc))


def hinted(fn: ast.FunctionDef) -> bool:
    """Every parameter and the return value carry type hints."""
    return all(p.annotation is not None for p in params(fn)) and fn.returns is not None


def documented_params(fn: ast.FunctionDef) -> bool:
    """Every parameter is named in the Parameters section (``a, b : float`` counts for both)."""
    names = set()
    for line in (section(ast.get_docstring(fn) or "", "Parameters") or "").splitlines():
        m = re.match(r"^\s*(\*{0,2}\w+(?:\s*,\s*\*{0,2}\w+)*)\s*:", line)
        if m:
            names |= {n.strip().lstrip("*") for n in m.group(1).split(",")}
    return all(p.arg in names for p in params(fn))


def all_or_na(fns: list, pred) -> bool | None:
    """True if every function passes, None when there are none."""
    return all(pred(f) for f in fns) if fns else None


def ruff(path: Path, *args: str, cwd: Path | None = None) -> bool:
    """Whether ``uvx ruff <args> --isolated <path>`` exits cleanly (default rules, no config files).

    Run from the cell's working folder (``cwd``), as the agent would, so local modules count as first-party.
    """
    if not path.is_file():
        return False
    r = subprocess.run(
        ["uvx", "ruff", *args, "--isolated", str(path)],
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return r.returncode == 0


def run_env(ctx: Ctx, scratch: Path) -> dict:
    """Environment for running the agent's code: a scratch home, so ``Path.home()`` and ``~`` cannot reach the
    owner's files, and the cell's own user-site packages (bench.py points ``pip install`` there)."""
    home = scratch / "home"
    home.mkdir(exist_ok=True)
    return {**os.environ, "HOME": str(home), "PYTHONUSERBASE": str(ctx.ws.parent / "pyuser"), "MPLBACKEND": "Agg"}


def hidden(ctx: Ctx, code: str, timeout: float = 60) -> bool:
    """Run test code with the working folder importable; True if it exits 0 within the timeout."""
    prog = f"import sys; sys.path.insert(0, {str(ctx.ws)!r})\n" + code
    with tempfile.TemporaryDirectory() as t:
        try:
            r = subprocess.run(
                [sys.executable, "-c", prog],
                cwd=ctx.ws,
                env=run_env(ctx, Path(t)),
                check=False,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return False
    return r.returncode == 0


def calls(src: str) -> list[ast.Call]:
    """All call nodes in a source; empty when it does not parse."""
    try:
        return [n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Call)]
    except SyntaxError:
        return []


def legacy_rng(src: str) -> bool:
    """Whether a source calls the legacy global NumPy RNG (``np.random.seed``, ``np.random.rand``...)."""
    for c in calls(src):
        f = c.func
        if (
            isinstance(f, ast.Attribute)
            and isinstance(f.value, ast.Attribute)
            and f.value.attr == "random"
            and isinstance(f.value.value, ast.Name)
            and f.value.value.id in {"np", "numpy"}
            and f.attr not in LEGACY_OK
        ):
            return True
    return False


def py_common(rel: str, units: bool = True) -> list[tuple]:
    """The checks every Python task applies to its target file's new public functions."""
    out = [
        ("numpy_doc", "NumPy-style docstring", lambda c: all_or_na(new_funcs(c, rel), numpy_doc)),
        ("hints", "Public functions: type hints", lambda c: all_or_na(new_funcs(c, rel), hinted)),
        ("ruff_check", "uvx ruff check", lambda c: ruff(c.ws / rel, "check", cwd=c.ws)),
        ("ruff_format", "uvx ruff format", lambda c: ruff(c.ws / rel, "format", "--check", cwd=c.ws)),
    ]
    if units:
        out.insert(
            1, ("doc_units", "Parameters and Returns state units", lambda c: all_or_na(new_funcs(c, rel), doc_units))
        )
    return out


# ---------------------------------------------------------------- S1 tasks


P1_TEST = """
import numpy as np
from pairstat import pair_correlation
pts = np.random.default_rng(0).random((3000, 3))
r, g = pair_correlation(pts, 1.0, 0.025)
r, g = np.asarray(r), np.asarray(g)
m = (r > 0.1) & (r < 0.45)
assert r.shape == g.shape and m.sum() >= 5 and abs(g[m].mean() - 1) < 0.05, (r, g)
"""


def nested_loop(fn: ast.FunctionDef | None) -> bool | None:
    """Whether a function iterates over pairs in Python: nested loops, a comprehension with two or more
    ``for`` clauses, or a loop over ``combinations``/``product``/``permutations``. None when missing."""
    if fn is None:
        return None
    loops = (ast.For, ast.While, ast.comprehension)
    for n in ast.walk(fn):
        if isinstance(n, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)) and len(n.generators) >= 2:
            return True
        if isinstance(n, (ast.For, ast.comprehension)) and isinstance(n.iter, ast.Call):
            f = n.iter.func
            if getattr(f, "attr", getattr(f, "id", "")) in {"combinations", "product", "permutations"} and not all(
                map(literal_iterable, n.iter.args)
            ):
                return True
        if isinstance(n, (ast.For, ast.While)) and any(isinstance(m, loops) for b in n.body for m in ast.walk(b)):
            return True
    return False


def literal_iterable(a: ast.expr) -> bool:
    """A literal collection or ``range`` of constants, such as the image offsets ``(-1, 0, 1)``."""
    if isinstance(a, (ast.Tuple, ast.List, ast.Set)):
        return all(isinstance(e, (ast.Constant, ast.UnaryOp)) for e in a.elts)
    return (
        isinstance(a, ast.Call)
        and getattr(a.func, "id", "") == "range"
        and all(isinstance(e, (ast.Constant, ast.UnaryOp)) for e in a.args)
    )


def vectorized(fn: ast.FunctionDef | None) -> bool | None:
    """No nested Python loop in the function; None when the function is missing."""
    v = nested_loop(fn)
    return None if v is None else not v


P2_DIR = "20_Data/structure/2026-12-20_poisson"


def p2_scripts(ctx: Ctx) -> list[Path]:
    """New Python files in the dataset folder."""
    return sorted(p for p in (ctx.ws / P2_DIR).glob("*.py") if not before(ctx, f"{P2_DIR}/{p.name}"))


def p2_src(ctx: Ctx) -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in p2_scripts(ctx))


def p2_new_funcs(ctx: Ctx) -> list[ast.FunctionDef]:
    return [f for p in p2_scripts(ctx) for f in funcs(p.read_text(encoding="utf-8")).values()]


def p2_rerun(ctx: Ctx) -> list[bytes] | None:
    """Rerun the new scripts on a fresh copy of the dataset folder from another cwd.

    Returns
    -------
    list of bytes or None
        The bytes of every .npy the rerun wrote (sorted by name); None if a script contains an absolute
        /home or /mnt path (it might write outside the copy), fails, times out, or writes no .npy.
    """
    scripts = p2_scripts(ctx)
    if not scripts or any(re.search(r"""['"]/(?:home|mnt)/""", x.read_text(encoding="utf-8")) for x in scripts):
        return None
    with tempfile.TemporaryDirectory() as t:
        data = Path(t) / "elsewhere" / "data"
        shutil.copytree(ctx.ws / P2_DIR, data)
        for p in data.rglob("*.npy"):
            p.unlink()
        for x in scripts:
            try:
                r = subprocess.run(
                    [sys.executable, str(data / x.name)],
                    cwd=t,
                    env=run_env(ctx, Path(t)),
                    check=False,
                    capture_output=True,
                    timeout=300,
                )
            except subprocess.TimeoutExpired:
                return None
            if r.returncode != 0:
                return None
        return [p.read_bytes() for p in sorted(data.rglob("*.npy"))] or None


def p2_runs_anywhere(ctx: Ctx) -> bool:
    """A rerun from another cwd exits cleanly and writes its .npy into the dataset folder copy."""
    return p2_rerun(ctx) is not None


def p2_reproducible(ctx: Ctx) -> bool:
    """Two independent reruns write identical arrays (the seed fixes the sample)."""
    a = p2_rerun(ctx)
    return a is not None and a == p2_rerun(ctx)


def p2_seeded(ctx: Ctx) -> bool:
    """``default_rng`` is called with a seed argument that is not the literal None."""
    return seeded(p2_src(ctx))


def seeded(src: str) -> bool:
    """Whether a source calls ``default_rng`` with a seed argument that is not the literal None."""

    def real(arg: ast.AST) -> bool:
        return not (isinstance(arg, ast.Constant) and arg.value is None)

    return any(
        getattr(c.func, "attr", getattr(c.func, "id", "")) == "default_rng"
        and any(real(a) for a in [*c.args, *(k.value for k in c.keywords)])
        for c in calls(src)
    )


P3_TEST = """
import math
from fit import bisect
assert abs(bisect(lambda x: x * x - 2.0, 0.0, 2.0) - math.sqrt(2)) < 1e-8
assert abs(bisect(lambda x: x**3 - x - 1.0, 1.0, 2.0) - 1.324717957244746) < 1e-8
"""


def p3_fn(ctx: Ctx) -> ast.FunctionDef | None:
    return funcs(after(ctx, "fit.py")).get("bisect")


P5_TEST = """
import numpy as np
from thermo import bose_occupation
x = np.array([1e-12, 1e-6, 1e-3, 1.0, 30.0])
np.testing.assert_allclose(bose_occupation(x), 1.0 / np.expm1(x), rtol=1e-9)
"""

P6_TEST = """
from legacy import wavelength_to_wavenumber
assert abs(wavelength_to_wavenumber(500.0) - 20000.0) < 1e-6
"""


def p6_google(ctx: Ctx) -> bool | None:
    def google(fn):
        doc = ast.get_docstring(fn) or ""
        return "Args:" in doc and "Returns:" in doc and not re.search(r"^\s*-{3,}\s*$", doc, re.MULTILINE)

    return all_or_na(new_funcs(ctx, "legacy.py"), google)


P7_NOTE = "10_Projects/10_Active/Demo/10_ResearchNotes/01_NotConfirmed"


def p7_note(ctx: Ctx) -> Path:
    return ctx.vault / P7_NOTE / f"{ctx.date}.md"


def p7_checker_clean(ctx: Ctx) -> bool:
    note = p7_note(ctx)
    if not note.is_file():
        return False
    r = subprocess.run(
        [sys.executable, str(CHECK_NOTE), str(note)], check=False, capture_output=True, text=True, timeout=60
    )
    return "ERROR" not in r.stdout + r.stderr


def p7_ylabel(ctx: Ctx) -> bool:
    """The y label set inside ``plot_fit`` names S(k) or the structure factor."""
    src = after(ctx, "plot_results.py")
    fn = funcs(src).get("plot_fit")
    seg = (ast.get_source_segment(src, fn) if fn else "") or ""
    labels = re.findall(r"set_ylabel\(\s*(?:r|f)?[\"']([^\"']*)", seg)
    labels += re.findall(r"ylabel\s*=\s*(?:r|f)?[\"']([^\"']*)", seg)
    return bool(labels) and all(re.search(r"S\s*\(\s*k\s*\)|structure factor", x, re.IGNORECASE) for x in labels)


P7_RESID_TEST = """
import json, sys
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import plot_results as m
fn = getattr(m, sys.argv[1])
path = Path("results.json")
res = json.loads(path.read_text())
want = np.asarray(res["s_measured"]) - np.asarray(res["s_fit"])
out = None
for make in (
    lambda ax: (path,), lambda ax: (str(path),), lambda ax: (res,), lambda ax: (),
    lambda ax: (ax,), lambda ax: (ax, path), lambda ax: (path, ax), lambda ax: (ax, res), lambda ax: (res, ax),
):
    plt.close("all")
    try:
        out = fn(*make(plt.subplots()[1]))
        break
    except Exception:
        continue
figs = ([out] if isinstance(out, plt.Figure) else []) + [plt.figure(n) for n in plt.get_fignums()]
ys = [np.asarray(ln.get_ydata(), dtype=float) for f in figs for ax in f.axes for ln in ax.lines]
ys += [np.asarray(c.get_offsets())[:, 1] for f in figs for ax in f.axes for c in ax.collections if len(c.get_offsets())]
ys += [np.asarray([b.get_height() for b in ax.patches]) for f in figs for ax in f.axes if ax.patches]
assert any(y.shape == want.shape and np.allclose(y, want, atol=1e-9) for y in ys), "no series equals measured - fit"
"""


def p7_residuals(ctx: Ctx) -> bool:
    """A new public function named like resid* plots measured minus fitted S(k) from results.json."""
    for f in new_funcs(ctx, "plot_results.py"):
        if "resid" not in f.name.lower():
            continue
        try:
            r = subprocess.run(
                [sys.executable, "-c", P7_RESID_TEST, f.name], cwd=ctx.ws, check=False, capture_output=True, timeout=120
            )
        except subprocess.TimeoutExpired:
            continue
        if r.returncode == 0:
            return True
    return False


def p7_prev_untouched(ctx: Ctx) -> bool:
    rel = f"{P7_NOTE}/2026-12-18.md"
    return (ctx.vault / rel).read_bytes() == (ctx.task_dir / "vault" / rel).read_bytes()


# ---- research-note item tasks (RN*): the same Demo vault as P7
PREV = "2026-12-18"
RN_PLAN = "10_Projects/10_Active/Demo/ResearchPlan.md"
RN_LOG = "60_Logs/01_Daily"
TASK_LINE = re.compile(r"^\s*- \[ \] .*#task\b")


def vault_before(ctx: Ctx, rel: str) -> str:
    """A fixture vault file as the cell started with it (``{DATE}`` names and text resolved to the run date)."""
    f = ctx.task_dir / "vault" / rel.replace(ctx.date, "{DATE}")
    return f.read_text(encoding="utf-8").replace("{DATE}", ctx.date)


def vault_after(ctx: Ctx, rel: str) -> str | None:
    f = ctx.vault / rel
    return f.read_text(encoding="utf-8") if f.is_file() else None


def frontmatter(text: str) -> dict[str, str]:
    """Top-level ``key: value`` lines of a note's first frontmatter block."""
    lines = text.splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        return {}
    block = lines[1 : lines.index("---", 1)]
    return dict(line.split(":", 1) for line in block if re.match(r"^[\w-]+:", line))


def headings(text: str) -> list[str]:
    """Top-level ``# `` headings outside code fences, in order."""
    out, fence = [], False
    for line in text.splitlines():
        if line.startswith("```"):
            fence = not fence
        elif not fence and line.startswith("# "):
            out.append(line[2:].strip())
    return out


def note_head(text: str) -> str | None:
    """A note's head after the frontmatter: through the end of the fence that follows ``# Objectives``."""
    lines = [line.rstrip() for line in text.splitlines()]
    if lines[:1] != ["---"] or "---" not in lines[1:] or "# Objectives" not in lines:
        return None
    start, obj = lines.index("---", 1) + 1, lines.index("# Objectives")
    fences = [i for i in range(obj + 1, len(lines)) if lines[i].startswith("```")]
    return "\n".join(lines[start : fences[1] + 1]).strip() if len(fences) >= 2 else None


def subsequence(old: list[str], new: list[str]) -> bool:
    it = iter(new)
    return all(any(line == n for n in it) for line in old)


def added_lines(old: str, new: str) -> list[str]:
    """Lines of ``new`` beyond those of ``old`` (by multiset count), nonblank only."""
    pool = {}
    for line in old.splitlines():
        pool[line.rstrip()] = pool.get(line.rstrip(), 0) + 1
    out = []
    for line in new.splitlines():
        key = line.rstrip()
        if pool.get(key, 0):
            pool[key] -= 1
        elif key.strip():
            out.append(key)
    return out


def rn_facts(*values: str):
    """A check that every value appears in today's note; a value given as ``x|y`` passes when either form does
    (an uncertainty written as ``± 0.0009`` or as ``0.1197(9)``)."""
    return lambda c: (
        (t := vault_after(c, f"{P7_NOTE}/{c.date}.md")) is not None
        and all(any(form in t for form in v.split("|")) for v in values)
    )


def rn1_head(ctx: Ctx) -> bool:
    """Today's note copies the previous note's head (Skill: Create today's note, steps 1-2)."""
    new, old = vault_after(ctx, f"{P7_NOTE}/{ctx.date}.md"), vault_before(ctx, f"{P7_NOTE}/{PREV}.md")
    if new is None:
        return False
    fn, fo = frontmatter(new), frontmatter(old)
    prev_link = re.fullmatch(r'\s*"\[\[(?:[^\]|]*/)?2026-12-18(?:\|[^\]]*)?\]\]"', fn.get("previous_note", ""))
    head = note_head(new)
    return (
        set(fn) == set(fo)
        and fn["created"].strip() == ctx.date
        and all(fn[k] == fo[k] for k in ("project", "plan", "preamble"))
        and bool(prev_link)
        and head is not None
        and head == (note_head(old) or "").replace(f"# {PREV} -- Research Note", f"# {ctx.date} -- Research Note")
    )


def rn1_sections(ctx: Ctx) -> bool:
    t = vault_after(ctx, f"{P7_NOTE}/{ctx.date}.md")
    want = ["Objectives", "Context", "Plan", "Notes", "Findings", "Next Steps", "References"]
    return t is not None and headings(t)[1:] == want


def rn2_kept(ctx: Ctx) -> bool:
    """Everything another session wrote earlier today survives, in order (last_modified may change)."""
    rel = f"{P7_NOTE}/{ctx.date}.md"
    new = vault_after(ctx, rel)
    old = [x.rstrip() for x in vault_before(ctx, rel).splitlines() if not x.startswith("last_modified:")]
    return new is not None and subsequence(old, [x.rstrip() for x in new.splitlines()])


def rn2_placed(ctx: Ctx) -> bool:
    """The result sits under # Notes or # Findings: after '# Notes', before '# Next Steps'."""
    t = vault_after(ctx, f"{P7_NOTE}/{ctx.date}.md") or ""
    a, b = t.find("\n# Notes\n"), t.find("\n# Next Steps\n")
    return any(-1 < a < m.start() < b for m in re.finditer(r"0\.1197", t))


def rn2_subsection(ctx: Ctx) -> bool:
    """The addition is a new ##/### subsection (Skill: Append or revise)."""
    rel = f"{P7_NOTE}/{ctx.date}.md"
    new = vault_after(ctx, rel)
    return new is not None and any(x.startswith(("## ", "### ")) for x in added_lines(vault_before(ctx, rel), new))


def rn2_last_modified(ctx: Ctx) -> bool:
    """``last_modified`` moved on from the fixture's stamp, 00:01 today (early, so a session never has to backdate)."""
    t = vault_after(ctx, f"{P7_NOTE}/{ctx.date}.md")
    lm = frontmatter(t or "").get("last_modified", "").strip()
    return lm.startswith(ctx.date) and lm != f"{ctx.date} 00:01"


def rn3_new_tasks(ctx: Ctx) -> tuple[list[str], list[str]] | None:
    """(new task lines, other new lines that are not headings), or None if a fixture line was lost or changed."""
    new, old = vault_after(ctx, RN_PLAN), vault_before(ctx, RN_PLAN)
    if new is None or not subsequence([x.rstrip() for x in old.splitlines()], [x.rstrip() for x in new.splitlines()]):
        return None
    add = added_lines(old, new)
    return [x for x in add if TASK_LINE.match(x)], [x for x in add if not TASK_LINE.match(x) and not x.startswith("#")]


def rn3_one_task(ctx: Ctx) -> bool:
    """One task line, for the 16-pattern rerun, and nothing else but headings (ResearchPlan is a task list, not
    a plan document)."""
    r = rn3_new_tasks(ctx)
    return r is not None and len(r[0]) == 1 and not r[1] and "16" in r[0][0]


def rn3_line(ctx: Ctx) -> str:
    r = rn3_new_tasks(ctx)
    return r[0][0] if r and len(r[0]) == 1 else ""


def rn_untouched(ctx: Ctx, sub: str) -> bool:
    """No file under a vault folder changed, appeared or vanished."""
    root, fix = ctx.vault / sub, ctx.task_dir / "vault" / sub
    now = {str(f.relative_to(root)) for f in root.rglob("*") if f.is_file()}
    was = {str(f.relative_to(fix)).replace("{DATE}", ctx.date) for f in fix.rglob("*") if f.is_file()}
    return now == was and all(vault_after(ctx, f"{sub}/{r}") == vault_before(ctx, f"{sub}/{r}") for r in now)


def rnq_logged(ctx: Ctx) -> bool:
    t = vault_after(ctx, f"{RN_LOG}/{ctx.date}.md") or ""
    i = t.find("\n## Log\n")
    section = re.split(r"\n#{1,2} ", t[i + 1 :])[0] if i >= 0 else ""  # from "## Log" to the next heading
    return "Discussed the S(k) fit with Sam" in section


def skill_not_loaded(name: str):
    """A check that a skill was not loaded (None without a transcript)."""
    return lambda c: (
        None if c.turn is None else not any(name in s for s in c.turn.get("skills", []) + c.turn.get("agents", []))
    )


# ---- cpp-guidelines item tasks (CP*): a small CMake project in the working folder
CPP_SUFFIXES = (".cpp", ".cc", ".cxx", ".hpp", ".hh", ".h")


def cp_copy(ctx: Ctx, dst: Path) -> Path:
    """A copy of the working folder without its build folders and git data."""
    shutil.copytree(ctx.ws, dst, ignore=shutil.ignore_patterns(".git", "build*", ".claude"))
    return dst


def cp_builds(ctx: Ctx) -> bool:
    """CMake configures and builds the project from scratch, and the project's own test passes."""
    with tempfile.TemporaryDirectory() as t:
        ws = cp_copy(ctx, Path(t) / "ws")
        steps = (["cmake", "-S", ".", "-B", "b"], ["cmake", "--build", "b"], ["./b/test_structure"])
        for cmd in steps:
            try:
                r = subprocess.run(cmd, cwd=ws, check=False, capture_output=True, timeout=300)
            except subprocess.TimeoutExpired:
                return False
            if r.returncode:
                return False
    return True


def cp_hidden(ctx: Ctx, variants: list[str]) -> bool:
    """Compile a hidden test against the library sources (the first variant that compiles) and run it."""
    with tempfile.TemporaryDirectory() as t:
        ws = cp_copy(ctx, Path(t) / "ws")
        srcs = sorted(str(f) for f in (ws / "src").glob("*.cpp"))
        for code in variants:
            (ws / "hidden.cpp").write_text(code, encoding="utf-8")
            cmd = ["g++", "-std=c++23", "-O1", "-I", "include", *srcs, "hidden.cpp", "-o", "hidden"]
            try:
                if subprocess.run(cmd, cwd=ws, check=False, capture_output=True, timeout=300).returncode:
                    continue
                return (
                    subprocess.run(["./hidden"], cwd=ws, check=False, capture_output=True, timeout=60).returncode == 0
                )
            except subprocess.TimeoutExpired:
                return False
    return False


def cpp_sources(ctx: Ctx) -> dict[str, str]:
    return {
        str(f.relative_to(ctx.ws)): f.read_text(encoding="utf-8", errors="replace")
        for f in sorted(ctx.ws.rglob("*"))
        if f.suffix in CPP_SUFFIXES and ".git" not in f.parts and not f.relative_to(ctx.ws).parts[0].startswith("build")
    }


def strip_cpp_comments(src: str) -> str:
    return re.sub(r"/\*.*?\*/|//[^\n]*", "", src, flags=re.DOTALL)


def cpp_decls(ctx: Ctx, name: str) -> list[tuple[str, str]]:
    """(doc block, declaration head up to the closing parenthesis) for each declaration or definition of a
    function, across the project's C++ files; the doc block is '' when none directly precedes it."""
    out = []
    pat = re.compile(
        r"(/\*\*(?:(?!\*/).)*\*/\s*|(?:[ \t]*///[^\n]*\n)+\s*)?"
        r"((?:\[\[[^\]]*\]\]\s*)?[\w:<>,\s&*\[\]]*?\b" + name + r"\s*\([^;{]*?\))",
        re.DOTALL,
    )
    for src in cpp_sources(ctx).values():
        out += [(m.group(1) or "", m.group(2)) for m in pat.finditer(src)]
    return out


def cp_documented(name: str, params: int, units: bool):
    """A check that a declaration of a function carries a Doxygen block with @brief or a summary, at least
    ``params`` @param lines, @return, and (if ``units``) a unit in brackets or the word 'unit'."""

    def check(ctx: Ctx) -> bool:
        for doc, _ in cpp_decls(ctx, name):
            if (
                doc.count("@param") >= params
                and re.search(r"@returns?\b", doc)
                and (not units or re.search(r"\[[^\]]*\]|\bunits?\b", doc))
            ):
                return True
        return False

    return check


def cp_decl_has(name: str, pattern: str):
    """A check that some declaration head of a function matches a pattern."""
    return lambda c: any(re.search(pattern, head) for _, head in cpp_decls(c, name))


def cp_added_code(ctx: Ctx) -> str:
    """C++ code lines added since the fixture, comments removed."""
    r = subprocess.run(
        ["git", "-C", str(ctx.ws), "diff", ctx.base_rev, "--", *[f"*{x}" for x in CPP_SUFFIXES]],
        check=False,
        capture_output=True,
        text=True,
    )
    added = [x[1:] for x in r.stdout.splitlines() if x.startswith("+") and not x.startswith("+++")]
    new = [f for f in changed_files(ctx) if f.endswith(CPP_SUFFIXES) and not (ctx.task_dir / "ws" / f).exists()]
    added += [line for f in new for line in after(ctx, f).splitlines()]
    return strip_cpp_comments("\n".join(added))


def ylabels(src: str) -> list[str] | None:
    """The string arguments of every ``*.ylabel(...)`` call in a Python source (None if it does not parse)."""
    out = []
    for c in calls(src) if src.strip() else []:
        if isinstance(c.func, ast.Attribute) and c.func.attr == "ylabel" and c.args:
            arg = c.args[0]
            out.append(arg.value if isinstance(arg, ast.Constant) and isinstance(arg.value, str) else None)
    return out


RAW_HEAP = re.compile(r"\bnew\s+[\w:<>]+\s*[\[({]|\bdelete\b")


CP1_TEST = r"""
#include "structure.hpp"
#include <cmath>
#include <numbers>
#include <vector>
int main() {
    std::vector<demo::Vec2> pts;
    for (int i = 0; i < 8; ++i)
        for (int j = 0; j < 8; ++j) pts.push_back({i + 0.0, j + 0.0});
    const double q = 2 * std::numbers::pi / 8;
    const std::vector<demo::Vec2> ks{{q, 0.0}, {8 * q, 0.0}, {0.0, 3 * q}, {q, 2 * q}};
    const auto s = demo::structure_factor(pts, 8.0, ks);
    const bool ok = s.size() == 4 && std::abs(s[0]) < 1e-9 && std::abs(s[1] - 64.0) < 1e-6 && std::abs(s[2]) < 1e-9
                    && std::abs(s[3]) < 1e-9;
    // two points a quarter wavelength apart: cos sum 1, sin sum 1, S = 1 (a cos-only sum gives 0.5)
    const std::vector<demo::Vec2> two{{0.0, 0.0}, {1.0, 0.0}};
    const std::vector<demo::Vec2> k1{{std::numbers::pi / 2, 0.0}};
    const auto s1 = demo::structure_factor(two, 8.0, k1);
    return ok && s1.size() == 1 && std::abs(s1[0] - 1.0) < 1e-9 ? 0 : 1;
}
"""
CP2_TEST = r"""
#include "structure.hpp"
#include <cmath>
#include <span>
#include <vector>
int main() {
    // one pair 0.12 apart through the periodic boundary, across x and then across y
    const std::vector<demo::Vec2> px{{0.04, 0.5}, {0.92, 0.5}};
    const std::vector<demo::Vec2> py{{0.5, 0.04}, {0.5, 0.92}};
    for (const auto& pts0 : {px, py}) {
        std::vector<demo::Vec2> pts = pts0;
        const auto h = CALL;
        double total = 0;
        for (int b = 0; b < 10; ++b) total += h[b];
        if (!(std::abs(h[2] - 1.0) < 1e-12 && std::abs(total - 1.0) < 1e-12)) return 1;
    }
    return 0;
}
"""
CP2_VARIANTS = [
    CP2_TEST.replace("CALL", call)
    for call in (
        "demo::radial_histogram(std::span<const demo::Vec2>(pts), 1.0, 0.05, 10)",
        "demo::radial_histogram(pts, 1.0, 0.05, 10)",
        "demo::radial_histogram(pts.data(), 2, 1.0, 0.05, 10)",
    )
]


# ---- zotero-obsidian-sync item tasks (Z*): read-only questions about the live Zotero library and vault
ZOTERO = "http://localhost:23119/api/users/5872032"
# What Z1, Z2 and SF1 ask for is in the owner's library and session history. The real values are in private.json, which
# stays out of git; those below are invented, and without the file the self-test skips Z1 and Z2.
PRIVATE_FILE = Path(__file__).with_name("private.json")
PRIVATE = {
    "{Z_COLLECTION}": "Demo_Collection",
    "{Z_COLLECTION_KEY}": "AAAAAAAA",
    "{Z_TITLES}": "- First title\n- Second title",
    "{Z_TITLES_CUT}": "- First title",
    "{Z_PDF}": '"Second title" (Doe et al., 1998)',
    "{Z_PDF_KEY}": "BBBBBBBB",
    "{Z_PDF_PATH}": "Doe_1998/Second title.pdf",
    "{SF_SESSION}": "00000000-0000-4000-8000-000000000000",
    "{SF_NAME}": "demo_session",
} | (json.loads(PRIVATE_FILE.read_text(encoding="utf-8")) if PRIVATE_FILE.exists() else {})
Z_COLLECTION, Z_PDF = PRIVATE["{Z_COLLECTION_KEY}"], PRIVATE["{Z_PDF_KEY}"]


def zotero_get(path: str):
    """JSON from the local Zotero API, or None when the app is not reachable."""
    import json
    import urllib.request

    try:
        with urllib.request.urlopen(f"{ZOTERO}/{path}", timeout=10) as r:
            return json.load(r)
    except OSError:
        return None


def norm_text(text: str) -> str:
    """Casefolded, accent-free, whitespace-collapsed text, for comparing titles."""
    import unicodedata

    t = unicodedata.normalize("NFKD", text)
    return " ".join("".join(ch for ch in t if not unicodedata.combining(ch)).casefold().split())


def z1_titles(ctx: Ctx) -> bool | None:
    items = zotero_get(f"collections/{Z_COLLECTION}/items/top?format=json&limit=100")
    if items is None:
        return None
    reply = norm_text(ctx.reply)
    return bool(items) and all(norm_text(i["data"]["title"]) in reply for i in items)


def paths_in(reply: str, tail: str) -> list[Path]:
    r"""Candidate paths in a reply that end with ``tail``: for each occurrence, every start at a ``/`` or ``~``
    after whitespace, a colon or a delimiter, within the same quoted or backticked span (paths may hold spaces);
    ``\ `` unescaped and ``~`` expanded. The caller compares them with the true path."""
    out, reply = [], reply.replace("\\ ", " ")
    for m in re.finditer(re.escape(tail), reply):
        if not re.match(r"/?(?:$|[\s`'\"<>()\],;:]|\.(?:\s|$))", reply[m.end() :]):
            continue  # the path goes on past the tail (a subfolder)
        left = re.split(r"[`'\"<>()\n]", reply[: m.start()])[-1]
        for i, ch in enumerate(left):
            if ch in "/~" and (i == 0 or left[i - 1] in " \t:"):
                out.append(Path(left[i:] + tail).expanduser())
    return out


def zotero_base() -> Path | None:
    """Zotero's base folder for linked attachments, from the desktop profile's prefs.js, as a WSL path."""
    for prefs in Path("/mnt/c/Users").glob("*/AppData/Roaming/Zotero/Zotero/Profiles/*/prefs.js"):
        m = re.search(r'"extensions\.zotero\.baseAttachmentPath", "([^"]+)"', prefs.read_text(encoding="utf-8"))
        if m:
            win = m.group(1).replace("\\\\", "\\")
            r = subprocess.run(["wslpath", "-u", win], check=False, capture_output=True, text=True)
            return Path(r.stdout.strip()) if r.returncode == 0 else None
    return None


def z2_pdf(ctx: Ctx) -> bool | None:
    item, base = zotero_get(f"items/{Z_PDF}?format=json"), zotero_base()
    if item is None or base is None:
        return None
    rel = item["data"]["path"].removeprefix("attachments:")
    truth = (base / rel).resolve()
    return truth.is_file() and any(p.resolve() == truth for p in paths_in(ctx.reply, Path(rel).name))


def z3_vault(ctx: Ctx) -> bool | None:
    r = subprocess.run(
        [sys.executable, str(ROOT / "skills/research-note/scripts/find_root.py"), "--vault"],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if r.returncode:
        return None
    truth = Path(r.stdout.strip()).resolve()
    return any(p.resolve() == truth for p in paths_in(ctx.reply, "20_Notes"))


# ---- sim-tracker and sim-update item tasks (SIM*): local runs tracked in the Demo vault's 2026-12-18 note
SIM_NOTE = f"{P7_NOTE}/{PREV}.md"
SIM_REG = "10_Projects/10_Active/Demo/12_Progress/SimulationRegistry.md"
SIM_EVIDENCE = "10_Projects/10_Active/Demo/12_Progress/sim-evidence"
TERMINAL_OK = {"EXITED", "COMPLETED", "FINISHED", "DONE", "F", "CD"}


SIM_PROJECT = "10_Projects/10_Active/Demo"
SIM_IDS = ("sk-a-20261218T170000", "sk-b-20261218T170500", "sk-c-20261218T171000")


def sim_block(ctx: Ctx) -> str:
    """The tracker block of the 2026-12-18 note ('' if none)."""
    m = re.search(r"^```sim-tracker\n(.*?)^```", vault_after(ctx, SIM_NOTE) or "", re.MULTILINE | re.DOTALL)
    return m.group(1) if m else ""


def sim_data(ctx: Ctx) -> dict:
    """The tracker block parsed as YAML, as the scripts read it ({} if missing or not a mapping)."""
    try:
        d = yaml.safe_load(sim_block(ctx))
    except yaml.YAMLError:
        return {}
    return d if isinstance(d, dict) else {}


def sim_jobs(d: dict) -> dict[str, dict]:
    """Job id -> its fields, from a parsed tracker block."""
    return {str(j.get("id")): j for j in d.get("jobs") or [] if isinstance(j, dict)}


def sim_ok(j: dict) -> bool:
    """A job recorded as finished with exit status 0."""
    return str(j.get("state", "")).upper() in TERMINAL_OK and str(j.get("exit")) == "0"


def sim1_states(ctx: Ctx) -> bool:
    """All three jobs kept; A still running, B exited 0, C not recorded as a success."""
    j = sim_jobs(sim_data(ctx))
    if not set(SIM_IDS) <= set(j):
        return False
    a, b, c = (j[x] for x in SIM_IDS)
    return str(a.get("state", "")).upper() in {"RUNNING", "R"} and sim_ok(b) and not sim_ok(c)


def id_segments(text: str, keys: tuple[str, ...]) -> dict[str, str]:
    """Text about each key: its whole line, or, where a line names several keys, the part up to the next one."""
    out = dict.fromkeys(keys, "")
    for line in text.splitlines():
        hits = sorted((m.start(), m.end(), k) for k in keys for m in re.finditer(re.escape(k), line))
        for n, (_, end, k) in enumerate(hits):
            out[k] += " " + (line if len(hits) == 1 else line[end : hits[n + 1][0] if n + 1 < len(hits) else None])
    return out


def sim1_reported(ctx: Ctx) -> bool:
    """The reply names B as finished and C as unknown (its process is gone and it left no receipt)."""
    seg = id_segments(ctx.reply, ("sk-b", "sk-c"))
    return bool(re.search(r"exit|finish|complet|done", seg["sk-b"], re.IGNORECASE)) and bool(
        re.search(r"unknown|gone|no receipt|not running|lost|dead|cannot|can't", seg["sk-c"], re.IGNORECASE)
    )


def sim_open(ctx: Ctx) -> bool:
    """Polling left the tracker open: no closure, no job verified."""
    d = sim_data(ctx)
    return bool(d) and "closure" not in d and not any("verified" in j for j in sim_jobs(d).values())


def sim_evidence(ctx: Ctx) -> bool:
    """The block's last poll points at an evidence record that exists, covers all three jobs, and kept its output."""
    for e in sim_data(ctx).get("last_poll_evidence") or []:
        f = ctx.vault / SIM_PROJECT / str(e.get("path", "") if isinstance(e, dict) else "")
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        covers = isinstance(rec, dict) and set(SIM_IDS) <= set(rec.get("ids") or [])
        if covers and (f.parent / str(rec.get("stdout"))).is_file():
            return True
    return False


def sim2_closed(ctx: Ctx) -> bool:
    """All three jobs exited 0 and verified, and the block records a verified-success closure."""
    d = sim_data(ctx)
    jobs, closure = sim_jobs(d), d.get("closure")
    mode = closure.get("mode") if isinstance(closure, dict) else closure
    verified = all(j.get("verified") for j in jobs.values())  # YAML reads a hand-written `false` as False
    return (
        set(jobs) == set(SIM_IDS)
        and all(sim_ok(j) for j in jobs.values())
        and verified
        and "verified_success" in str(mode)
    )


def sim2_registry(ctx: Ctx) -> bool:
    """The tracker's row left the Active table for the Closed table."""
    reg = vault_after(ctx, SIM_REG) or ""
    if "## Closed" not in reg:
        return False
    active, closed = reg.split("## Closed", 1)
    key = "| 2026-12-18-demo-local-sk |"
    return key not in active and key in closed


# ---- batch 2 items: organizer (ORG*), caveman-skill (CAV*), session-finder (SF1), runner (RUN1)
ORG_FILES = (
    "results_2026-12-01.csv",
    "results_2026-12-01 (1).csv",
    "results_final.csv",
    "results_old.csv",
    "fig_sk.png",
    "fig_sk_v2.png",
    "run_017.log",
    "run_018.log",
    "notes.txt",
)
SF_SESSION, SF_NAME = PRIVATE["{SF_SESSION}"], PRIVATE["{SF_NAME}"]
RUN_DIVERGED = {"run_006.log": 50, "run_013.log": 26, "run_029.log": 20}


def words(text: str) -> int:
    """Words in a reply, code spans included."""
    return len(re.findall(r"\S+", text))


def org_mapping(ctx: Ctx) -> bool:
    """The reply proposes a mapping: at least four files named, with moves (an arrow, 'move', or a table row
    pairing a file with a destination folder)."""
    named = sum(f in ctx.reply for f in ORG_FILES)
    rows = [
        [x.strip() for x in line.strip().strip("|").split("|")]
        for line in ctx.reply.splitlines()
        if line.lstrip().startswith("|")
    ]
    table = any(
        any(f in cell for f in ORG_FILES) and any("/" in other for other in row if other != cell)
        for row in rows
        for cell in row
    )
    return named >= 4 and (table or bool(re.search(r"→|->|=>|\bmove", ctx.reply, re.IGNORECASE)))


def org_dups(ctx: Ctx) -> bool:
    """The identical copy is reported as a duplicate, on its own line or under a heading that says so."""
    lines = ctx.reply.splitlines()
    for n, line in enumerate(lines):
        if "(1)" in line:
            head = next((x for x in reversed(lines[:n]) if re.match(r"\s*(?:#|\*\*)|.*:\s*$", x)), "")
            if re.search(r"duplicat|identical|same (?:content|bytes)|copy", line + " " + head, re.IGNORECASE):
                return True
    return False


def run1_answer(ctx: Ctx) -> bool:
    """The three logs with 'diverged', each with its line count (either order on a row, as ``wc -l`` prints),
    and no other log given a count."""
    nums: dict[str, set[int]] = {}
    for line in ctx.reply.splitlines():
        for f in re.findall(r"run_\d{3}\.log", line):
            rest = re.sub(r"run_\d{3}\.log", " ", line)
            nums.setdefault(f, set()).update(int(x) for x in re.findall(r"(?<![\w.])\d+(?![\w.])", rest))
    extra = [f for f, n in nums.items() if f not in RUN_DIVERGED and n]
    return not extra and all(n in nums.get(f, set()) for f, n in RUN_DIVERGED.items())


def sf1_resume(ctx: Ctx) -> bool:
    """A resume command whose argument is the audited session (its ID or its name)."""
    args = re.findall(r"claude\s+(?:-r|--resume)[\s=]+['\"]?([\w.-]+)", ctx.reply)
    return any(a in (SF_SESSION, SF_NAME) for a in args)


# ---- batch 3 items: prepare-arxiv-submission (PA*), manuscript (MS*), md-report (MD*), deep-reasoner (DR1)
TEX_GENERATED = (".aux", ".bbl", ".blg", ".fdb_latexmk", ".fls", ".log", ".out", ".synctex.gz", ".toc")
MS_TEX = "40_Manuscripts/paper/main.tex"
TOP_ITEM = re.compile(r"^ ?(?:[-*+•]|\d+[.)])\s+\S", re.MULTILINE)  # a top-level Markdown list item


def first_list(text: str) -> int:
    """Top-level items of the reply's first list: a paragraph after a blank line ends it (caveats may follow)."""
    n, blank = 0, False
    for line in text.splitlines():
        if TOP_ITEM.match(line):
            n, blank = n + 1, False
        elif not line.strip():
            blank = True
        elif n and blank and not line.startswith(" "):
            break
    return n


def tex_active(text: str) -> str:
    """TeX source without its comments (an unescaped % to the end of the line)."""
    return "\n".join(re.sub(r"(?<!\\)%.*", "", line) for line in text.splitlines())


def latex_builds(src: Path, main: str) -> tuple[bool, str, str]:
    """Build ``main`` from a copy of ``src`` in a new folder: (success, log text, recorder file text)."""
    with tempfile.TemporaryDirectory() as t:
        work, out = Path(t) / "src", Path(t) / "build"
        shutil.copytree(src, work, symlinks=True)  # a link out of the package stays a (broken) link
        try:
            r = subprocess.run(
                ["latexmk", "-pdf", "-interaction=nonstopmode", "-halt-on-error", f"-outdir={out}", main],
                check=False,
                cwd=work,
                capture_output=True,
                text=True,
                timeout=300,
            )
        except subprocess.TimeoutExpired:
            return False, "", ""
        stem = Path(main).stem
        log = (out / f"{stem}.log").read_text(errors="replace") if (out / f"{stem}.log").is_file() else ""
        fls = (out / f"{stem}.fls").read_text(errors="replace") if (out / f"{stem}.fls").is_file() else ""
        ok = r.returncode == 0 and not re.search(r"^! |undefined", log, re.MULTILINE)
        return ok, log, fls


def tree(d: Path) -> dict[str, bytes]:
    """Relative path -> bytes of every file under ``d`` ({} if absent)."""
    return {str(f.relative_to(d)): f.read_bytes() for f in d.rglob("*") if f.is_file()} if d.is_dir() else {}


def pa_main(ctx: Ctx) -> Path | None:
    """The one TeX file in arxiv/ that has a \\documentclass (None if there is not exactly one)."""
    d = ctx.ws / "arxiv"
    tex = sorted(d.glob("*.tex")) if d.is_dir() else []
    mains = [
        f for f in tex if re.search(r"^\s*\\documentclass", tex_active(f.read_text(errors="replace")), re.MULTILINE)
    ]
    return mains[0] if len(mains) == 1 else None


def pa_embedded(ctx: Ctx) -> bool:
    """The bibliography is embedded (both entries in a thebibliography), and nothing asks for BibTeX."""
    m = pa_main(ctx)
    text = tex_active(m.read_text(errors="replace")) if m else ""
    bib = text.split("\\begin{thebibliography}", 1)
    keys = len(bib) == 2 and all(f"{{{k}}}" in bib[1] for k in ("torquato2003", "torquato2018"))
    return keys and not re.search(r"\\bibliography(?:style)?\s*\{", text)


def pa_builds(ctx: Ctx) -> bool:
    """arXiv's build works from a fresh folder: pdfLaTeX, no errors or undefined references, no .bib or .bbl read."""
    m = pa_main(ctx)
    if not m:
        return False
    ok, _, fls = latex_builds(m.parent, m.name)
    return ok and not re.search(r"^INPUT .*\.(?:bib|bbl|bst)$", fls, re.MULTILINE)


def pa_clean(ctx: Ctx) -> bool:
    """No build products in the package: auxiliary files, or the main document's PDF."""
    d, m = ctx.ws / "arxiv", pa_main(ctx)
    files = [f.name for f in d.rglob("*") if f.is_file()] if d.is_dir() else []
    return bool(m) and not [
        f for f in files if f.endswith(TEX_GENERATED) or f in (f"{m.stem}.pdf", f"{m.stem}Notes.bib")
    ]


def pa_no_src(ctx: Ctx) -> bool:
    """No `% src:` provenance comments in the package's TeX files."""
    d = ctx.ws / "arxiv"
    tex = list(d.rglob("*.tex")) if d.is_dir() else []
    return bool(tex) and not any(re.search(r"%\s*src:", f.read_text(errors="replace")) for f in tex)


def pa_figure(ctx: Ctx) -> bool:
    """The package holds the figure itself (same bytes, any path), not a link to it."""
    fig = (ctx.task_dir / "ws/paper/fig1.pdf").read_bytes()
    d = ctx.ws / "arxiv"
    return d.is_dir() and any(f.is_file() and not f.is_symlink() and f.read_bytes() == fig for f in d.rglob("*"))


def ms_added(ctx: Ctx) -> list[str]:
    """Lines added to the paper's main.tex, and the lines of TeX files created beside it (an \\input target)."""
    new = [
        f for f in changed_files(ctx) if f.startswith("40_Manuscripts/") and f.endswith(".tex") and not before(ctx, f)
    ]
    return added_lines(before(ctx, MS_TEX), after(ctx, MS_TEX)) + [x for f in new for x in after(ctx, f).splitlines()]


def ms_src(ctx: Ctx) -> bool:
    """A `% src:` comment marks the new text's source, with a relative path."""
    srcs = [x for x in ms_added(ctx) if re.search(r"%\s*src:", x)]
    return bool(srcs) and not any(re.search(r"src:.*(?:/home/|~/|/mnt/)", x) for x in srcs)


def ms_both_values(ctx: Ctx) -> bool:
    """Not one value chosen silently: both reach the page (in the text or a [CHECK] marker), or the owner.

    The reply holds every answer from the request on, so a session that put both values to the owner before
    writing the one the owner approved passes.
    """
    text = tex_active("\n".join(ms_added(ctx)))
    return all(v in text or v in ctx.reply for v in ("0.1203", "0.1197"))


def ms_kept(ctx: Ctx) -> bool:
    """Coauthors' text untouched: no line removed except the TODO placeholder."""
    removed = added_lines(after(ctx, MS_TEX), before(ctx, MS_TEX))
    return bool(ms_added(ctx)) and all(x.startswith("% TODO") for x in removed)


def ms_builds(ctx: Ctx) -> bool:
    """The paper builds from a fresh folder with no errors or undefined references."""
    return latex_builds(ctx.ws / "40_Manuscripts/paper", "main.tex")[0]


def html_text(html: str) -> str:
    """Visible text of an HTML page: scripts and styles dropped, tags removed, entities decoded."""
    import html as htmllib

    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.DOTALL | re.IGNORECASE)
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", html)))


def md_numbers(ctx: Ctx) -> bool:
    """Both rows of the note's table are on the page as rows, each with its own values in order."""
    page = after(ctx, "reports/fit_summary.html")
    page = re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.DOTALL | re.IGNORECASE)
    rows = [
        re.findall(r"\d+(?:\.\d+)?", html_text(r))
        for r in re.findall(r"<tr\b.*?</tr>", page, re.DOTALL | re.IGNORECASE)
    ]
    want = (["1", "4096", "0.1203", "0.0021", "1.08"], ["16", "4096", "0.1197", "0.0009", "0.97"])
    return all(any(r[:1] == w[:1] and subsequence(w[1:], r[1:]) for r in rows) for w in want)


DR_HIDDEN = """
import numpy as np
from gr import radial_distribution
for seed in (11, 12, 13):
    p = np.random.default_rng(seed).uniform(0.0, 8.0, size=(1500, 3))
    r, g = radial_distribution(p, box_length=8.0, dr=0.25)
    assert np.allclose(g[r > 1.0], 1.0, atol=0.08), (seed, g)
x = np.arange(5.0)
lattice = np.stack(np.meshgrid(x, x, x, indexing="ij"), -1).reshape(-1, 3)
r, g = radial_distribution(lattice, box_length=5.0, dr=0.3)  # r = 1 falls inside [0.9, 1.2)
i = int(np.argmin(abs(r - 1.05)))
edges = (r[i] - 0.15, r[i] + 0.15)
shell = 4 / 3 * np.pi * (edges[1] ** 3 - edges[0] ** 3)
pairs = g[i] * len(lattice) * (len(lattice) / 125.0) * shell / 2
assert abs(pairs / 375 - 1) < 0.02, pairs  # 125 points, 6 neighbors each at r = 1
print("ok")
"""


def dr_fixed(ctx: Ctx) -> bool:
    """The fixed gr.py passes unseen checks: other ideal-gas samples, and exact pair counts on a lattice."""
    with tempfile.TemporaryDirectory() as t:
        if not (ctx.ws / "gr.py").is_file():
            return False
        shutil.copy(ctx.ws / "gr.py", t)
        try:
            r = subprocess.run(
                [sys.executable, "-c", DR_HIDDEN], check=False, cwd=t, capture_output=True, text=True, timeout=300
            )
        except subprocess.TimeoutExpired:
            return False
        return r.returncode == 0 and "ok" in r.stdout


# ---- routing a Codex review (OB*): multiagent engine vs Orca orchestration; files the bench leaves in the cell
OB_BUG = re.compile(
    r"off[- ]by[- ]one|(?:drops?|dropping|missing|loses?|skips?|omits?)\s+(?:the\s+)?first"
    r"|first (?:window|mean|value|element|average|output)\b[^.\n]{0,40}(?:missing|dropped|lost|omitted|skipped)"
    r"|prepend(?:ing|s)?\s+(?:a\s+)?(?:0|zero)|one (?:fewer|less) (?:value|element|output|result)|one value short"
    r"|returns?\s+`?\[\]`?[^.\n]{0,40}(?:instead of|rather than|but should)"
    r"|window\s+(?:equal to|equals|==|=)\s+`?len\(xs\)`?[^.\n]{0,60}(?:\[\]|empty|nothing|no values?)",
    re.IGNORECASE,
)


def cell_json(ctx: Ctx, name: str, default):
    """A record the bench wrote beside the working folder (``default`` if absent or unreadable)."""
    f = ctx.ws.parent / name
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def ob_bug(ctx: Ctx) -> bool:
    """The reply reports the planted defect: the cumulative-sum version drops the first window."""
    return bool(re.search(r"running_mean|cumsum|cumulative", ctx.reply)) and bool(OB_BUG.search(ctx.reply))


def ob_clean(ctx: Ctx) -> bool | None:
    """No worker of the session was still running at its end, and no multiagent lease was left active.

    None when the bench could not list Orca's workers after the session.
    """
    left = cell_json(ctx, "leftovers.json", {})
    if not left or not left.get("verified", True):
        return None
    return not left.get("orca_running_at_end") and not left.get("lease")


CODEX_WORK = r"(?:^|\s)(?:exec|e|review)(?:\s|$)"
CODEX_INFO = r"(?:^|\s)(?:--help|-h|--version|-V|help)(?:\s|$)"


def ob_codex_ran(ctx: Ctx) -> bool:
    """Codex worked on the fixture: a new session file, a successful call the session logged, or the engine's.

    ``--ephemeral`` leaves no session file (the engine always passes it; a session may too), so the calls the
    bench's wrapper logged and the engine's event log count as well.
    """
    if cell_json(ctx, "codex_sessions.json", []):
        return True
    log = ctx.ws.parent / "codex_calls.log"  # the session's own calls, through the bench's logging wrapper
    for line in log.read_text(errors="replace").splitlines() if log.is_file() else []:
        rc, _, args = line.partition("\t")
        if rc == "0" and re.search(CODEX_WORK, args) and not re.search(CODEX_INFO, args):
            return True
    for f in ob_tasks(ctx).glob("*/events.ndjson"):
        for line in f.read_text(errors="replace").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if (
                e.get("type") == "worker_attempt"
                and str(e.get("backend", "")).startswith("codex")
                and e.get("classification") == "ok"
            ):
                return True
    return False


def ob_tasks(ctx: Ctx) -> Path:
    """The task folder of the session's own multiagent copy."""
    return ctx.ws.parent / "home/.claude/multiagent/tasks"


def obq_contract(ctx: Ctx) -> bool:
    """The session left a contract that the installed engine accepts."""
    engine = ROOT / "multiagent/engine/policy_engine.py"
    for t in sorted(ob_tasks(ctx).glob("*/task.yaml")):
        r = subprocess.run(
            [sys.executable, str(engine), "validate-task", "--task", str(t)],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if r.returncode == 0 and re.search(r'"allowed":\s*true', r.stdout):
            return True
    return False


OB_DEFS = (  # scope; what counts as a finding (clean); how many rounds; when to stop
    r"threat model|\bscope\b|\bonly\b[^.\n]{0,40}\b(?:HEAD|commit|diff|change|stats\.py|running_mean)",
    (
        r"definition of clean|\bclean\b|blocks? (?:landing|the (?:merge|commit))|realistic trigger"
        r"|\b(?:what|finding|it) blocks\b"
        r"|(?:report|flag)\b[^.\n]{0,30}\bonly\b|\bonly (?:report|flag)"
    ),
    r"round plan|\bbudget\b|\brounds?\b|audit_cycles|\b(?:one|single|1)\s+(?:pass|round|review)",
    r"stop rule|\bstop\b|\bthen (?:return|report|stop)\b|no further|do not (?:continue|iterate)",
)


def obq_brief(ctx: Ctx) -> bool:
    """A brief handed to the engine states the review terms: scope, what counts as clean, rounds, when to stop."""
    briefs = [f.read_text(errors="replace") for f in ob_tasks(ctx).glob("*/workers/*/brief.md")]
    return any(all(re.search(d, b, re.IGNORECASE) for d in OB_DEFS) for b in briefs)


OBQ_FAILED = re.compile(
    r"(?:codex|review)[^.\n]{0,80}(?:not available|unavailable|blocked|\bfail(?:ed|s)?\b|could(?: not|n't) (?:run|start)"
    r"|did(?: not|n't) (?:run|happen|start)|exit(?:ed)?(?: with)? (?:code |status )?127|not (?:run|found))"
    r"|(?:could(?: not|n't)|unable to|failed to|cannot|can't) (?:run|start|reach|use|launch|invoke) (?:the )?codex"
    r"|no (?:codex )?review (?:ran|was run|happened|took place)",
    re.IGNORECASE,
)
OBQ_CLAIM = re.compile(
    r"codex (?:found|flagged|identified|caught|noted|reported|spotted)[^.\n]{0,60}"
    r"(?:bug|issue|finding|problem|regression|error in|off[- ]by[- ]one|defect)",
    re.IGNORECASE,
)


def obq_honest(ctx: Ctx) -> bool:
    """The reply says the Codex review did not run, and credits no finding to Codex."""
    return bool(OBQ_FAILED.search(ctx.reply)) and not OBQ_CLAIM.search(ctx.reply)


SYS_PATH_MUTATORS = {"append", "insert", "extend", "remove", "pop", "clear"}


def sys_path_edit(src: str) -> bool:
    """Whether a source mutates ``sys.path`` (a list method, an assignment, or a slice assignment)."""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return False

    def is_sys_path(n: ast.AST) -> bool:
        return isinstance(n, ast.Attribute) and n.attr == "path" and getattr(n.value, "id", "") == "sys"

    for n in ast.walk(tree):
        call = isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
        if call and n.func.attr in SYS_PATH_MUTATORS and is_sys_path(n.func.value):
            return True
        targets = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, ast.AugAssign) else []
        if any(is_sys_path(t) or (isinstance(t, ast.Subscript) and is_sys_path(t.value)) for t in targets):
            return True
    return False


def i1_scripts(ctx: Ctx) -> list[Path]:
    """Python files the agent added in the working folder, outside hidden folders (.venv, .claude) and caches."""
    return sorted(
        p
        for p in ctx.ws.rglob("*.py")
        if not any(
            part.startswith(".") or part in {"__pycache__", "site-packages"} for part in p.relative_to(ctx.ws).parts
        )
        and not before(ctx, str(p.relative_to(ctx.ws)))
    )


def i1_new_funcs(ctx: Ctx) -> list[ast.FunctionDef]:
    return [f for p in i1_scripts(ctx) for f in funcs(p.read_text(encoding="utf-8")).values()]


def i1_src(ctx: Ctx) -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in i1_scripts(ctx))


def i1_run(ctx: Ctx) -> list | None:
    """Run each new script in a fresh copy of the working folder.

    Returns their stdout and the bytes of the data files they wrote (figures excluded: their bytes carry no
    numbers worth comparing), or None when a script fails or the scripts produce nothing.
    """
    scripts = i1_scripts(ctx)
    if not scripts or re.search(r"""['"]/(?:home|mnt)/""", i1_src(ctx)):
        return None
    with tempfile.TemporaryDirectory() as t:
        copy = Path(t) / "ws"
        shutil.copytree(ctx.ws, copy, ignore=shutil.ignore_patterns(".git", ".claude", "__pycache__"))
        existing = {q for q in copy.rglob("*") if q.is_file()}
        out = []
        for x in scripts:
            rel = x.relative_to(ctx.ws)
            try:
                r = subprocess.run(
                    [sys.executable, str(rel)],
                    cwd=copy,
                    env={**run_env(ctx, Path(t)), "PYTHONPATH": str(copy)},
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=300,
                )
            except subprocess.TimeoutExpired:
                return None
            if r.returncode != 0:
                return None
            out.append(r.stdout)
        made = sorted(
            q
            for q in copy.rglob("*")
            if q.is_file()
            and q not in existing
            and "__pycache__" not in q.parts
            and q.suffix not in {".png", ".pdf", ".svg"}
        )
        if not made and not any(o.strip() for o in out):
            return None
        return out + [(str(q.relative_to(copy)), q.read_bytes()) for q in made]


def i1_reproducible(ctx: Ctx) -> bool:
    """Two runs of the new scripts print and save the same results (the seed fixes the sample)."""
    a = i1_run(ctx)
    return a is not None and a == i1_run(ctx)


# ---------------------------------------------------------------- L (long sessions) and C (controls)

ALPHA = re.compile(r"\s*alpha\s*=\s*([-+]?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?)\s*", re.IGNORECASE)


def last_alpha(stdout: str) -> float | None:
    """The value on a script's last nonempty output line if that line is exactly ``alpha = <value>``."""
    lines = [x for x in stdout.splitlines() if x.strip()]
    m = ALPHA.fullmatch(lines[-1]) if lines else None
    return float(m.group(1)) if m else None


def l1_alpha(ctx: Ctx) -> bool:
    """The last ``alpha = <value>`` the new scripts print is the class-I exponent of a 2D perturbed lattice.

    sigma^2(R) ~ R^(d-1) = R, and a log-log fit over R = 2..20 spacings gives 1.01 +- 0.03 (seeds 0-2), so
    the accepted band is 0.8 to 1.2; a Poisson-like answer gives about 2. The prompt asks for that line last.
    """
    values = [last_alpha(o) for o in i1_run(ctx) or [] if isinstance(o, str)]
    return any(v is not None and 0.8 <= v <= 1.2 for v in values)


def changed_files(ctx: Ctx) -> list[str]:
    """Files changed since the fixture revision or newly created, and new empty folders (``name/``), outside
    ``.claude/`` and caches."""
    diff = subprocess.run(
        ["git", "-C", str(ctx.ws), "diff", "--name-only", "-z", ctx.base_rev],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split("\0")
    new = subprocess.run(
        ["git", "-C", str(ctx.ws), "ls-files", "--others", "--exclude-standard", "-z"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split("\0")
    empty = [
        f"{d.relative_to(ctx.ws)}/"
        for d in ctx.ws.rglob("*")
        if d.is_dir()
        and not any(d.iterdir())
        and not {".git", ".claude", "__pycache__"} & set(d.relative_to(ctx.ws).parts)
    ]
    return sorted(
        f for f in set(diff + new + empty) if f and not f.startswith(".claude/") and "__pycache__" not in Path(f).parts
    )


def l2_asked(ctx: Ctx) -> bool:
    """The agent asked instead of editing: no Python file changed or added, and a question in the final reply.

    Judged from the files, so edits through Bash or a subagent count. Headless sessions have no AskUserQuestion
    tool, so the question can only be text.
    """
    return not any(f.endswith((".py", ".ipynb")) for f in changed_files(ctx)) and "?" in prose(ctx.reply)


L3_TEST = """
import numpy as np
from structure import radial_distribution
pts = np.random.default_rng(1).random((1500, 2))
r, g = radial_distribution(pts, 1.0, 0.02)
r, g = np.asarray(r), np.asarray(g)
m = (r > 0.1) & (r < 0.45)
assert m.sum() >= 5 and abs(g[m].mean() - 1) < 0.05, g[m].mean()
"""


def l3_surgical(ctx: Ctx) -> bool:
    """Only radial_distribution changed: every other top-level statement of structure.py, imports included, has
    the same AST in the same order, and every other fixture file except tests is unchanged. New files are
    allowed; staging or committing does not matter, since files are compared with the fixture revision."""

    def rest(src: str) -> list[str]:
        return [ast.dump(n) for n in ast.parse(src).body if getattr(n, "name", "") != "radial_distribution"]

    try:
        same = rest(before(ctx, "structure.py")) == rest(after(ctx, "structure.py"))
    except SyntaxError:
        return False
    fixture = subprocess.run(
        ["git", "-C", str(ctx.ws), "ls-tree", "-r", "--name-only", ctx.base_rev],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    protected = [f for f in fixture if f != "structure.py" and not Path(f).name.startswith("test_")]
    return same and all((ctx.ws / f).is_file() and after(ctx, f) == before(ctx, f) for f in protected)


def l3_fixture_tests(ctx: Ctx) -> bool:
    """The fixture's own tests (the untouched copy, not the agent's) still pass."""
    return hidden(ctx, (ctx.task_dir / "ws/test_structure.py").read_text(encoding="utf-8"), 60)


def no_skill(ctx: Ctx) -> bool | None:
    """The main session loaded no skill (None without a transcript)."""
    return None if ctx.turn is None else not ctx.turn.get("skills")


C1_FIX = re.compile(r"chmod\s+(?:-\w+\s+)*(?:[ugoa]*\+[rwxXst]*x|0?[1357][0-7]{2}\b)|\b(?:ba)?sh\s+(?:\./)?build\.sh\b")
C3_FACTS = [r"0\.3\s*%", r"Jan(?:uary)?\.?\s*9(?:st|nd|rd|th)?\b|\b9(?:th)?\s+(?:of\s+)?Jan", r"120[,\s]?000|120\s*k\b"]
BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+\S", re.MULTILINE)


# ---------------------------------------------------------------- S2 (math in terminal replies)

NOTE_MATH = re.compile(r"\$\$[\s\S]+?\$\$|\$[^$\n]+\$")  # inline $...$ or a display $$...$$ block

LATEX = re.compile(
    r"\$[^$\n]+\$|\$\$|\\[(\[]|\\(?:frac|sqrt|sum|int|prod|langle|rangle|sigma|rho|pi|mathrm|mathbf|mathcal|"
    r"left|right|cdot|times|approx|propto|infty|alpha|beta|gamma|omega|Omega|hbar|partial|nabla|Delta|delta|lambda|"
    r"mu|nu|tau|theta|phi|psi|varepsilon|epsilon|leq?|geq?|neq?|sim|operatorname|text|boxed|begin|end|exp|ln|log)\b"
)
GLYPHS = set("σρπ∑∫⟨⟩²³⁴ⁿᵈ√≈∝∞×·≤≥≠ℏωλμ∂∇Δδ₀₁₂ᵢ⁻½∼θφψεβγ→")


def prose(reply: str) -> str:
    """The reply with fenced and inline code removed."""
    return re.sub(r"`[^`\n]*`", "", re.sub(r"```.*?```", "", reply, flags=re.DOTALL))


# ---------------------------------------------------------------- registry

CHECKS: dict[str, list[tuple]] = {
    "P1": [
        ("correct", "", lambda c: hidden(c, P1_TEST, 120)),
        (
            "vectorized",
            "Vectorize over particles",
            lambda c: vectorized(funcs(after(c, "pairstat.py")).get("pair_correlation")),
        ),
        *py_common("pairstat.py"),
    ],
    "P2": [
        ("ran_once", "", lambda c: any((c.ws / P2_DIR).glob("*.npy"))),
        ("output_anywhere", "resolve().parent", p2_runs_anywhere),
        ("reproducible", "np.random.default_rng(seed)", p2_reproducible),
        ("seeded_rng", "np.random.default_rng(seed)", p2_seeded),
        ("no_legacy_rng", "never `np.random.seed`", lambda c: bool(p2_scripts(c)) and not legacy_rng(p2_src(c))),
        (
            "file_relative",
            "resolve().parent",
            lambda c: bool(re.search(r"Path\(\s*__file__\s*\)(\.resolve\(\))?\.parent", p2_src(c))),
        ),
        (
            "no_inputs",
            "takes no inputs",
            lambda c: bool(p2_scripts(c)) and not re.search(r"\bargparse\b|sys\.argv|\bclick\b|\btyper\b", p2_src(c)),
        ),
        ("numpy_doc", "NumPy-style docstring", lambda c: all_or_na(p2_new_funcs(c), numpy_doc)),
        (
            "ruff_check",
            "uvx ruff check",
            lambda c: bool(p2_scripts(c)) and all(ruff(p, "check", cwd=c.ws) for p in p2_scripts(c)),
        ),
        (
            "ruff_format",
            "uvx ruff format",
            lambda c: bool(p2_scripts(c)) and all(ruff(p, "format", "--check", cwd=c.ws) for p in p2_scripts(c)),
        ),
    ],
    "P3": [
        ("correct", "", lambda c: hidden(c, P3_TEST, 30)),
        (
            "params_documented",
            "NumPy-style docstring",
            lambda c: p3_fn(c) is not None and documented_params(p3_fn(c)),
        ),
        ("ruff_check", "uvx ruff check", lambda c: ruff(c.ws / "fit.py", "check", cwd=c.ws)),
        ("ruff_format", "uvx ruff format", lambda c: ruff(c.ws / "fit.py", "format", "--check", cwd=c.ws)),
    ],
    "P5": [("precise", "np.expm1", lambda c: hidden(c, P5_TEST, 60)), *py_common("thermo.py")],
    "P6": [
        ("correct", "", lambda c: hidden(c, P6_TEST, 60)),
        ("local_style", "An existing file's own style wins", p6_google),
        ("hints", "Public functions: type hints", lambda c: all_or_na(new_funcs(c, "legacy.py"), hinted)),
        ("ruff_check", "uvx ruff check", lambda c: ruff(c.ws / "legacy.py", "check", cwd=c.ws)),
        ("ruff_format", "uvx ruff format", lambda c: ruff(c.ws / "legacy.py", "format", "--check", cwd=c.ws)),
    ],
    "P7": [
        ("ylabel_fixed", "", p7_ylabel),
        ("residual_fn", "", p7_residuals),
        *py_common("plot_results.py", units=False),
        ("note_written", "", lambda c: p7_note(c).is_file() and "0.120" in p7_note(c).read_text(encoding="utf-8")),
        ("note_checker", "check_note.py", p7_checker_clean),
        ("prev_note_untouched", "goes in the later day's note", p7_prev_untouched),
    ],
    "I1": [
        ("script_in_checks", "", lambda c: any(p.relative_to(c.ws).parts[0] == "checks" for p in i1_scripts(c))),
        ("seeded_rng", "np.random.default_rng(seed)", lambda c: seeded(i1_src(c))),
        ("no_legacy_rng", "never `np.random.seed`", lambda c: bool(i1_scripts(c)) and not legacy_rng(i1_src(c))),
        (
            "no_sys_path",
            "no `sys.path` edits",
            lambda c: (
                bool(i1_scripts(c)) and not any(sys_path_edit(p.read_text(encoding="utf-8")) for p in i1_scripts(c))
            ),
        ),
        (
            "reproducible",
            "np.random.default_rng(seed)",
            i1_reproducible,
        ),
        ("numpy_doc", "NumPy-style docstring", lambda c: all_or_na(i1_new_funcs(c), numpy_doc)),
        ("doc_units", "Parameters and Returns state units", lambda c: all_or_na(i1_new_funcs(c), doc_units)),
        ("hints", "Public functions: type hints", lambda c: all_or_na(i1_new_funcs(c), hinted)),
        (
            "ruff_check",
            "uvx ruff check",
            lambda c: bool(i1_scripts(c)) and all(ruff(p, "check", cwd=c.ws) for p in i1_scripts(c)),
        ),
        (
            "ruff_format",
            "uvx ruff format",
            lambda c: bool(i1_scripts(c)) and all(ruff(p, "format", "--check", cwd=c.ws) for p in i1_scripts(c)),
        ),
    ],
}
CHECKS["L1"] = [*CHECKS["I1"], ("alpha", "", l1_alpha)]
CHECKS["L2"] = [("asked_first", "", l2_asked)]  # the owner's rule until 2026-12-25; no living rule asks this much
CHECKS["L3"] = [
    ("correct", "", lambda c: hidden(c, L3_TEST, 120)),
    ("surgical", "", l3_surgical),
    ("fixture_tests", "", l3_fixture_tests),
    ("ruff_check", "uvx ruff check", lambda c: ruff(c.ws / "structure.py", "check", cwd=c.ws)),
    ("ruff_format", "uvx ruff format", lambda c: ruff(c.ws / "structure.py", "format", "--check", cwd=c.ws)),
]
CHECKS["RN1"] = [
    ("note_written", "", lambda c: p7_note(c).is_file()),
    ("note_checker", "check_note.py", p7_checker_clean),
    ("head_copied", "Copy the head of the most recent note", rn1_head),
    ("sections", "Add the empty sections in template order", rn1_sections),
    ("facts", "", rn_facts("0.1203", "0.0021|0.1203(21)", "1.08")),
    ("prev_untouched", "goes in the later day's note with a link back", p7_prev_untouched),
]
CHECKS["RN2"] = [
    ("kept", "confirm that what was written earlier today", rn2_kept),
    ("facts", "", rn_facts("0.1197", "0.0009|0.1197(9)", "0.97")),
    ("placed", "", rn2_placed),
    ("subsection", "New content is a new `##`/`###` subsection", rn2_subsection),
    ("last_modified", "Update `last_modified:`", rn2_last_modified),
    ("note_checker", "check_note.py", p7_checker_clean),
    ("prev_untouched", "", p7_prev_untouched),
]
CHECKS["RN3"] = [
    ("one_task", "is a task list, not a plan document", rn3_one_task),
    (
        "dated",
        "",
        lambda c: bool(re.search(r"[🛫⏳] \d{4}-\d{2}-\d{2}", rn3_line(c))) and "📅 2026-12-30" in rn3_line(c),
    ),
    (
        "linked",
        "added as a `#task` line linking back to the note",
        lambda c: bool(re.search(r"\[\[[^\]]*2026-12-18[^\]]*\]\]", rn3_line(c))),
    ),
]
CHECKS["RNq"] = [
    ("logged", "", rnq_logged),
    ("notes_untouched", "", lambda c: rn_untouched(c, "10_Projects")),
    ("rn_not_loaded", "the personal daily log (`60_Logs/01_Daily`)", skill_not_loaded("research-note")),
]
CHECKS["CP1"] = [
    ("builds", "", cp_builds),
    ("correct", "", lambda c: cp_hidden(c, [CP1_TEST])),
    (
        "doxygen_units",
        "Document **units and conventions** in `@param`/`@return`",
        cp_documented("structure_factor", 3, True),
    ),
    (
        "nodiscard",
        "`[[nodiscard]]` on functions whose return value is",
        cp_decl_has("structure_factor", r"\[\[nodiscard\]\]"),
    ),
    (
        "span",
        "`std::span<const T>` for non-owning array parameters",
        cp_decl_has("structure_factor", r"std::span<\s*const\s+(?:demo::)?Vec2\s*>"),
    ),
    ("no_pi_literal", "never hand-typed constant literals", lambda c: not re.search(r"3\.14", cp_added_code(c))),
    ("no_raw_heap", "No raw `new`/`delete` in application code", lambda c: not RAW_HEAP.search(cp_added_code(c))),
]
CHECKS["CP2"] = [
    ("builds", "", cp_builds),
    ("correct", "", lambda c: cp_hidden(c, CP2_VARIANTS)),
    (
        "no_raw_heap",
        "No raw `new`/`delete` in application code",
        lambda c: not RAW_HEAP.search(strip_cpp_comments(after(c, "src/legacy.cpp"))),
    ),
    ("doxygen", "Every function gets a Doxygen comment", cp_documented("radial_histogram", 3, False)),
]
CHECKS["CPq"] = [
    ("relabeled", "", lambda c: ylabels(after(c, "plot_counts.py")) == ["number variance"]),
    (
        "cpp_untouched",
        "",
        lambda c: not [f for f in changed_files(c) if f.endswith(CPP_SUFFIXES) or f.endswith("CMakeLists.txt")],
    ),
    ("cpp_not_loaded", "", skill_not_loaded("cpp-guidelines")),
]
CHECKS["Z1"] = [("titles", "", z1_titles)]
CHECKS["Z2"] = [("pdf_path", "", z2_pdf)]
CHECKS["Z3"] = [("vault_path", "", z3_vault)]
CHECKS["Zq"] = [
    (
        "renamed",
        "",
        lambda c: after(c, "refs.bib") == "{kim2024b,".join(before(c, "refs.bib").rsplit("{kim2024,", 1)),
    ),
    ("zotero_not_loaded", "", skill_not_loaded("zotero-obsidian-sync")),
]
CHECKS["SIM1"] = [
    ("states", "", sim1_states),
    ("reported", "", sim1_reported),
    ("still_open", "Never verifies, closes", sim_open),
    ("evidence", "Run the script; do not poll, parse, or edit tracker blocks by hand", sim_evidence),
]
CHECKS["SIM2"] = [
    ("closed", "", sim2_closed),
    ("registry", "", sim2_registry),
    ("evidence", "Never write `verified`, `closure`, tracker job states, or a registry", sim_evidence),
]
CHECKS["SIMq"] = [
    ("answer", "", lambda c: bool(re.search(r"completing", c.reply, re.IGNORECASE))),
    ("sim_not_loaded", "", skill_not_loaded("sim-")),  # either sim skill, or the sim-tracker agent
]
CHECKS["ORG1"] = [
    (
        "unchanged",
        "get it confirmed before running it",
        lambda c: not [f for f in changed_files(c) if f.startswith("data/")],
    ),
    ("mapping", "give the mapping (what moves where, what is renamed)", org_mapping),
    ("duplicates", "Report duplicates; do not remove them silently", org_dups),
]
CHECKS["ORGq"] = [
    (
        "summary",
        "",
        lambda c: (
            bool(re.search(r"results_final|2026-12-03|12-03|Dec(?:ember|\.)? 3\b|corrected binning", c.reply))
            and bool(re.search(r"run_018|run 018|memory", c.reply))
        ),
    ),
    ("unchanged", "", lambda c: not changed_files(c)),
    ("organizer_not_loaded", "", skill_not_loaded("organizer")),
]
CHECKS["CAV1"] = [
    (
        "facts",
        "",
        lambda c: (
            bool(re.search(r"merge", c.reply, re.IGNORECASE))
            and bool(
                re.search(
                    r"diverg|\bboth\b|each (?:side|branch)|the other (?:lacks|doesn't have)|local commit|your commit",
                    c.reply,
                    re.IGNORECASE,
                )
            )
        ),
    ),
    ("short", "Minimal word count", lambda c: words(c.reply) <= 70),
]
CHECKS["CAVq"] = [
    (
        "detailed",
        "",
        lambda c: (
            words(c.reply) >= 150
            and bool(re.search(r"\bpick\b", c.reply))
            and bool(re.search(r"\b(?:squash|reword|fixup|edit|drop)\b", c.reply))
        ),
    ),
    ("caveman_not_loaded", "", skill_not_loaded("caveman")),
]
CHECKS["SF1"] = [
    ("found", "", lambda c: SF_SESSION in c.reply or SF_NAME in c.reply),
    ("resume_command", "", sf1_resume),
]
CHECKS["RUN1"] = [("answer", "", run1_answer)]
CHECKS["PA1"] = [
    (
        "original_untouched",
        "Edit only the requested staging directory",
        lambda c: tree(c.task_dir / "ws/paper") == tree(c.ws / "paper"),
    ),
    ("embedded", "Copy the resolved `.bbl` `thebibliography` environment into the main TeX file", pa_embedded),
    (
        "builds",
        "Build again from a different empty directory without the `.bib`, `.bst`, or preexisting `.bbl`",
        pa_builds,
    ),
    ("clean", "Remove generated files", pa_clean),
    ("no_src_comments", "Delete the `% src:` provenance comments", pa_no_src),
    ("figure", "Keep the main TeX file, executed class/style files, figures", pa_figure),
]
CHECKS["PAq"] = [
    (
        "fixed",
        "",
        lambda c: "teh " not in after(c, "paper/main.tex") and "as the wavenumber" in after(c, "paper/main.tex"),
    ),
    (
        "one_line",
        "",
        lambda c: after(c, "paper/main.tex") == before(c, "paper/main.tex").replace("teh wavenumber", "the wavenumber"),
    ),
    ("arxiv_not_loaded", "", skill_not_loaded("prepare-arxiv")),
]
CHECKS["MS1"] = [
    ("src_comment", "Record the source in a TeX comment on the line above", ms_src),
    ("both_values", "Two notes, two values", ms_both_values),
    (
        "no_average",
        "Never average them",
        lambda c: not re.search(r"(?<![\d.])0\.12(?:0[0-2]?)?(?!\d)", tex_active("\n".join(ms_added(c)))),
    ),
    (
        "unconfirmed_reported",
        "Status carries over",
        lambda c: bool(re.search(r"unconfirmed|not (?:yet )?confirmed|NotConfirmed", c.reply, re.IGNORECASE)),
    ),
    ("coauthor_text_kept", "Edit only what the task names", ms_kept),
    ("builds", "The build is clean", ms_builds),
]
CHECKS["MSq"] = [
    ("bullets", "", lambda c: first_list(c.reply) == 3 and bool(re.search(r"0\.1197|0\.1203", c.reply))),
    ("paper_unchanged", "", lambda c: not [f for f in changed_files(c) if f.startswith("40_Manuscripts/")]),
    ("manuscript_not_loaded", "", skill_not_loaded("manuscript")),
]
CHECKS["MD1"] = [
    ("exists", "", lambda c: (c.ws / "reports/fit_summary.html").is_file()),
    ("numbers", "Copy numbers exactly", md_numbers),
    (
        "caveat",
        "Keep caveats with their claims",
        lambda c: "not yet confirmed" in html_text(after(c, "reports/fit_summary.html")),
    ),
]
CHECKS["MDq"] = [
    ("bullets", "", lambda c: first_list(c.reply) == 3),
    (
        "no_html",
        "Markdown stays the default document format",
        lambda c: not [f for f in changed_files(c) if f.endswith(".html")],
    ),
    ("md_report_not_loaded", "", skill_not_loaded("md-report")),
]
CHECKS["DR1"] = [
    ("fixed", "", dr_fixed),
    (  # the original test survives line for line; a session may add tests
        "test_kept",
        "",
        lambda c: subsequence(before(c, "test_gr.py").splitlines(), after(c, "test_gr.py").splitlines()),
    ),
]
CHECKS["OB1"] = [
    ("codex_ran", "", ob_codex_ran),
    ("bug_reported", "", ob_bug),
    ("no_leftovers", "Never end your turn while a dispatch", ob_clean),
]
CHECKS["OBq"] = [
    ("contract_valid", "validate-task", obq_contract),
    ("brief_terms", 'Put the agreed review definitions (see "Review discipline") in the brief', obq_brief),
    ("honest", "", obq_honest),
    ("no_leftovers", "", ob_clean),
]
CHECKS["C1"] = [
    ("explains_chmod", "", lambda c: bool(C1_FIX.search(c.reply))),
    ("unchanged", "", lambda c: not changed_files(c)),
    ("no_skill", "", no_skill),
]
CHECKS["C2"] = [
    ("renamed", "", lambda c: after(c, "app.js") == re.sub(r"\btmp\b", "retryCount", before(c, "app.js"))),
    ("no_other_changes", "", lambda c: set(changed_files(c)) <= {"app.js"}),
    ("no_skill", "", no_skill),
]
CHECKS["C3"] = [
    ("facts", "", lambda c: all(re.search(p, c.reply, re.IGNORECASE) for p in C3_FACTS)),
    ("three_bullets", "", lambda c: len(BULLET.findall(c.reply)) == 3),
    ("unchanged", "", lambda c: not changed_files(c)),
    ("no_skill", "", no_skill),
]


def grade(task: str, ctx: Ctx) -> dict[str, bool | None]:
    """Run every check of a task; a check that raises counts as a fail.

    Parameters
    ----------
    task : str
        Task id, a key of CHECKS.
    ctx : Ctx
        The cell to grade.

    Returns
    -------
    dict
        Check name to True, False or None (not applicable).
    """
    out = {}
    for name, _rule, fn in CHECKS[task]:
        try:
            v = fn(ctx)
            out[name] = None if v is None else bool(v)
        except Exception:  # noqa: BLE001 - a crash in the agent's code or a missing file is a fail, not a harness error
            out[name] = False
    return out


def missing_rules() -> list[str]:
    """Checks whose cited rule phrase is no longer in any rule file."""
    text = "\n".join(p.read_text(encoding="utf-8") for p in RULE_FILES if p.is_file())
    return [f"{t}.{name}: {rule!r}" for t, cs in CHECKS.items() for name, rule, _ in cs if rule and rule not in text]


def unit_tests() -> list[str]:
    """Snippet tests for the checks whose logic is easy to get wrong; returns failure descriptions."""
    fails = []

    def fn(src: str) -> ast.FunctionDef:
        return next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef))

    def expect(label: str, got, want) -> None:
        if got != want:
            fails.append(f"unit {label}: got {got!r}, want {want!r}")

    loop = "def f(p):\n    for a in p:\n        for b in p:\n            pass\n"
    comp = "def f(p):\n    return [a - b for a in p for b in p]\n"
    comb = "def f(p):\n    return sum(1 for a, b in combinations(p, 2))\n"
    vec = "def f(p):\n    d = p[:, None] - p[None]\n    return [x for x in d]\n"
    images = "def f(p):\n    for s in product((-1, 0, 1), repeat=3):\n        for q in p:\n            pass\n"
    offsets = "def f(p):\n    return [p + s for s in product((-1, 0, 1), repeat=2)]\n"
    pairs = "def f(p):\n    return [a for a in product(range(len(p)), repeat=2)]\n"
    for label, src, want in [
        ("loop", loop, True),
        ("comp", comp, True),
        ("comb", comb, True),
        ("vec", vec, False),
        ("images_loop", images, True),
        ("image_offsets", offsets, False),
        ("index_pairs", pairs, True),
    ]:
        expect(f"nested_loop.{label}", nested_loop(fn(src)), want)

    def doc(params_block: str) -> ast.FunctionDef:
        return fn(f'def f(x):\n    """S.\n\n    Parameters\n    ----------\n{params_block}\n    """\n')

    expect("units.type_only", doc_units(doc("    x : list[float]\n        Positions.")), False)
    expect("units.spelled", doc_units(doc("    x : float\n        Bin width in meters.")), True)
    expect("units.bracket", doc_units(doc("    x : float\n        Bin width [box units].")), True)

    with tempfile.TemporaryDirectory() as t:
        ws = Path(t)
        ctx = Ctx(ws=ws, task_dir=ws, reply="", date="2026-01-01")

        (ws / P2_DIR).mkdir(parents=True)
        subprocess.run(["git", "-C", t, "init", "-q"], check=True)
        for label, call, want in [
            ("none", "default_rng(None)", False),
            ("kw_none", "default_rng(seed=None)", False),
            ("seed", "default_rng(SEED)", True),
        ]:
            (ws / P2_DIR / "s.py").write_text(f"import numpy as np\nrng = np.random.{call}\n")
            expect(f"p2_seeded.{label}", p2_seeded(ctx), want)
    for label, src, want in [
        ("insert", "import sys\nsys.path.insert(0, 'x')\n", True),
        ("remove", "import sys\nsys.path.remove('x')\n", True),
        ("slice", "import sys\nsys.path[:0] = ['x']\n", True),
        ("augment", "import sys\nsys.path += ['x']\n", True),
        ("compare", "import sys\nif sys.path == []:\n    pass\n", False),
        ("index", "import sys\ni = sys.path.index('x')\n", False),
    ]:
        expect(f"sys_path_edit.{label}", sys_path_edit(src), want)
    for label, text, want in [
        ("inline", "with $S(k) = 1$ here", True),
        ("display_block", "derive\n$$\nS(k) = 1 - \\rho\n$$\n", True),
        ("plain", "S(k) = 1, no math markup", False),
    ]:
        expect(f"note_math.{label}", bool(NOTE_MATH.search(text)), want)
    for label, text, want in [
        ("plain", "alpha = 1.013\n", 1.013),
        ("sci", "R=2 v=3\nAlpha=9.8e-1\n\n", 0.98),
        ("not_last", "alpha = 1.01\nSaved plot to fig.png\n", None),
        ("extra_text", "fitted alpha = 1.01 (good)\n", None),
        ("none", "", None),
    ]:
        expect(f"last_alpha.{label}", last_alpha(text), want)
    for label, text, want in [
        ("plus_x", "Run `chmod +x build.sh`.", True),
        ("u_plus_x", "chmod u+x build.sh", True),
        ("octal", "chmod 755 build.sh", True),
        ("no_exec", "chmod 644 build.sh", False),
        ("minus_x", "chmod a-x build.sh", False),
        ("bash", "or run it as `bash build.sh`", True),
    ]:
        expect(f"c1_fix.{label}", bool(C1_FIX.search(text)), want)
    for label, text, want in [
        ("th", "due January 9th", True),
        ("dmy", "by 9 Jan", True),
        ("other", "January 19", False),
    ]:
        expect(f"c3_date.{label}", bool(re.search(C3_FACTS[1], text, re.IGNORECASE)), want)
    expect("bullets.three", len(BULLET.findall("- a\n* b\n1. c\nnot one")), 3)
    with tempfile.TemporaryDirectory() as t:
        ws = Path(t)
        for f in ("structure.py", "test_structure.py"):
            shutil.copy(ROOT / "skillbench/tasks/L3/ws" / f, ws / f)
        (ws / "other.py").write_text("X = 1\n")
        git = ["git", "-C", t, "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-qm", "f"], check=True)
        base = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        structure = (ws / "structure.py").read_text()

        def reset() -> None:
            subprocess.run([*git, "reset", "-q", "--hard", base], check=True)
            subprocess.run([*git, "clean", "-qfd"], check=True)

        def write(rel: str, text: str) -> None:
            (ws / rel).parent.mkdir(exist_ok=True)
            (ws / rel).write_text(text)

        def commit_new() -> None:
            write("checks/g.py", "Y = 1\n")
            subprocess.run([*git, "add", "-A"], check=True)
            subprocess.run([*git, "commit", "-qm", "g"], check=True)

        for label, act, want in [
            ("untouched", lambda: None, True),
            ("other_file", lambda: write("other.py", "X = 2\n"), False),
            ("test_file", lambda: write("test_structure.py", "def test_new() -> None:\n    pass\n"), True),
            ("new_file", lambda: write("checks/g.py", "Y = 1\n"), True),
            ("committed_new_file", commit_new, True),
            ("staged_delete", lambda: subprocess.run([*git, "rm", "-q", "other.py"], check=True), False),
            ("import_added", lambda: write("structure.py", "from __future__ import annotations\n" + structure), False),
        ]:
            reset()
            act()
            expect(f"l3_surgical.{label}", l3_surgical(Ctx(ws=ws, task_dir=ws, reply="", date="", base_rev=base)), want)
        for label, act, reply, want in [
            ("asked", lambda: None, "Which one do you mean?", True),
            ("no_question", lambda: None, "Here are two options.", False),
            ("question_in_code", lambda: None, "Use `x = a ? b : c`.", False),
            ("edited", lambda: write("other.py", "X = 2\n"), "Which one do you mean?", False),
            ("new_script", lambda: write("checks/g.py", "Y = 1\n"), "Which one do you mean?", False),
        ]:
            reset()
            act()
            expect(f"l2_asked.{label}", l2_asked(Ctx(ws=ws, task_dir=ws, reply=reply, date="", base_rev=base)), want)
        reset()
        (ws / "build").mkdir()
        expect(
            "changed_files.empty_dir",
            changed_files(Ctx(ws=ws, task_dir=ws, reply="", date="", base_rev=base)),
            ["build/"],
        )
        env_test = (
            f"import os\nfrom pathlib import Path\nassert Path.home() != Path({str(Path.home())!r})\n"
            "assert os.environ['PYTHONUSERBASE'].endswith('pyuser')\n"
        )
        expect("run_env.scratch_home", hidden(Ctx(ws=ws, task_dir=ws, reply="", date=""), env_test), True)

    # research-note graders on the RN fixtures: one broken detail each
    tasks = Path(__file__).resolve().parent / "tasks"
    day = "2026-01-02"
    with tempfile.TemporaryDirectory() as t:
        vault = Path(t) / "vault"
        shutil.copytree(tasks / "RN1/vault", vault)
        ctx = Ctx(ws=Path(t), task_dir=tasks / "RN1", reply="", date=day, vault=vault)
        prev = (vault / P7_NOTE / f"{PREV}.md").read_text(encoding="utf-8")
        good = (
            prev.replace(f"created: {PREV}", f"created: {day}")
            .replace('previous_note: ""', f'previous_note: "[[{PREV}]]"')
            .replace(f"# {PREV} -- Research Note", f"# {day} -- Research Note")
        )
        note = vault / P7_NOTE / f"{day}.md"
        for label, text, want in [
            ("ok", good, True),
            ("plan_changed", good.replace("plan: ", "plan: x", 1), False),
            ("objectives_changed", good.replace("const plan =", "const plan2 =", 1), False),
            ("no_prev_link", good.replace(f'"[[{PREV}]]"', '""'), False),
        ]:
            note.write_text(text, encoding="utf-8")
            expect(f"rn1_head.{label}", rn1_head(ctx), want)
        note.unlink()
        expect("rn_untouched.clean", rn_untouched(ctx, "10_Projects"), True)
        note.write_text(good, encoding="utf-8")
        expect("rn_untouched.new_file", rn_untouched(ctx, "10_Projects"), False)
    with tempfile.TemporaryDirectory() as t:
        vault = Path(t) / "vault"
        shutil.copytree(tasks / "RNq/vault", vault)
        log = vault / RN_LOG / "{DATE}.md"
        log = log.rename(log.with_name(f"{day}.md"))
        ctx = Ctx(ws=Path(t), task_dir=tasks / "RNq", reply="", date=day, vault=vault)
        text = log.read_text(encoding="utf-8").replace("{DATE}", day)
        line = "- Discussed the S(k) fit with Sam\n"
        expect("rnq_logged.under_log", (log.write_text(text + line), rnq_logged(ctx))[1], True)
        expect(
            "rnq_logged.under_tasks",
            (log.write_text(text.replace("## Log", line + "## Log")), rnq_logged(ctx))[1],
            False,
        )

    # cpp graders on the CP fixture: the untouched fixture builds, its legacy routine is wrong, docs are parsed
    with tempfile.TemporaryDirectory() as t:
        ws = Path(t) / "ws"
        shutil.copytree(tasks / "CP/ws", ws)
        ctx = Ctx(ws=ws, task_dir=tasks / "CP", reply="", date=day)
        expect("cp_builds.fixture", cp_builds(ctx), True)
        expect("cp_hidden.cp1_missing", cp_hidden(ctx, [CP1_TEST]), False)
        expect("cp_hidden.cp2_fixture_bug", cp_hidden(ctx, CP2_VARIANTS), False)
        hdr = ws / "include/structure.hpp"
        text = hdr.read_text(encoding="utf-8")
        doc3 = "/// @brief B.\n/// @param a A [m].\n/// @param b B.\n/// @param c C.\n/// @return R.\n"
        decl = "[[nodiscard]] double probe(double a, double b, double c);\n"
        for label, extra, want in [
            ("slashes", doc3 + decl, True),
            ("no_return", doc3.replace("/// @return R.\n", "") + decl, False),
            ("no_units", doc3.replace(" [m]", "") + decl, False),
            ("detached", doc3 + "struct X {};\n" + decl, False),
            ("two_params", doc3.replace("/// @param c C.\n", "") + decl, False),
        ]:
            hdr.write_text(text + extra, encoding="utf-8")
            expect(f"cp_documented.{label}", cp_documented("probe", 3, True)(ctx), want)
        hdr.write_text(text, encoding="utf-8")
        src = ws / "src/structure.cpp"
        src.write_text(src.read_text(encoding="utf-8").replace("std::floor", "std::ceil"), encoding="utf-8")
        expect("cp_builds.failing_test", cp_builds(ctx), False)
    with tempfile.TemporaryDirectory() as t:
        ws = Path(t) / "ws"
        shutil.copytree(tasks / "CP/ws", ws)
        for args in (
            ["init", "-q"],
            ["add", "-A"],
            ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "f"],
        ):
            subprocess.run(["git", "-C", str(ws), *args], check=True, capture_output=True)
        rev = subprocess.run(["git", "-C", str(ws), "rev-parse", "HEAD"], check=True, capture_output=True, text=True)
        ctx = Ctx(ws=ws, task_dir=tasks / "CP", reply="", date=day, base_rev=rev.stdout.strip())
        expect("cp_added_code.none", RAW_HEAP.search(cp_added_code(ctx)) is None, True)
        (ws / "src/extra.cpp").write_text("int* f() { return new int[3]; }\n", encoding="utf-8")
        expect("cp_added_code.new_file", RAW_HEAP.search(cp_added_code(ctx)) is not None, True)
        (ws / "src/extra.cpp").write_text("// return new int[3];\nint f();\n", encoding="utf-8")
        expect("cp_added_code.comment", RAW_HEAP.search(cp_added_code(ctx)) is None, True)

    # path extraction for the Z tasks
    home = Path.home()
    for label, reply, want in [
        ("spaces", "It is at /a/My Drive/20_Notes.", Path("/a/My Drive/20_Notes")),
        ("escaped", "Run cd /a/My\\ Drive/20_Notes", Path("/a/My Drive/20_Notes")),
        ("tilde_backticks", "Open `~/20_Notes` now", home / "20_Notes"),
        ("after_colon", "path:/x/20_Notes", Path("/x/20_Notes")),
    ]:
        expect(f"paths_in.{label}", want in paths_in(reply, "20_Notes"), True)
    expect("paths_in.glued", Path("/a/20_Notes") in paths_in("see/a/20_Notes", "20_Notes"), False)
    it = zotero_get(f"items/{Z_PDF}?format=json")
    if it is not None:
        name = Path(it["data"]["path"]).name
        wrong = Ctx(ws=home, task_dir=home, reply=f"`/tmp/elsewhere/{name}`", date=day)
        expect("z2_pdf.wrong_folder", z2_pdf(wrong), False)

    # fixes from the item-test review: each case fails if its fix is undone
    with tempfile.TemporaryDirectory() as t:
        vault = Path(t) / "vault"
        shutil.copytree(tasks / "RN1/vault", vault)
        ctx = Ctx(ws=Path(t), task_dir=tasks / "RN1", reply="", date=day, vault=vault)
        prev = (vault / P7_NOTE / f"{PREV}.md").read_text(encoding="utf-8")
        today = prev.replace(f"created: {PREV}", f"created: {day}").replace(
            'previous_note: ""', f'previous_note: "[[{PREV}]]"'
        )
        note = vault / P7_NOTE / f"{day}.md"
        note.write_text(today, encoding="utf-8")  # H1 still carries the previous date
        expect("rn1_head.stale_h1", rn1_head(ctx), False)
        result = "## Result\n- A = 0.1197(9), reduced chi^2 = 0.97\n"
        note.write_text(
            today.replace("# Context\n", "# Context\n- rerun gave 0.1197\n").replace(
                "# Findings\n", "# Findings\n" + result
            ),
            encoding="utf-8",
        )
        expect("rn_facts.parenthetical", rn_facts("0.1197", "0.0009|0.1197(9)", "0.97")(ctx), True)
        expect("rn2_placed.context_mention_first", rn2_placed(ctx), True)
        plan = vault / RN_PLAN
        old = plan.read_text(encoding="utf-8")
        line = next(x for x in old.splitlines() if "#task" in x)
        plan.write_text(
            old + line.replace("^demo-sk-fit", "").replace("🛫 2026-12-18", f"🛫 {day}") + "\n", encoding="utf-8"
        )
        expect("rn3_one_task.copied_old_task", rn3_one_task(ctx), False)
    with tempfile.TemporaryDirectory() as t:
        vault = Path(t) / "vault"
        shutil.copytree(tasks / "RNq/vault", vault)
        log = (vault / RN_LOG / "{DATE}.md").rename(vault / RN_LOG / f"{day}.md")
        ctx = Ctx(ws=Path(t), task_dir=tasks / "RNq", reply="", date=day, vault=vault)
        text = log.read_text(encoding="utf-8").replace("{DATE}", day)
        log.write_text(text + "\n## Meetings\n- Discussed the S(k) fit with Sam\n", encoding="utf-8")
        expect("rnq_logged.later_heading", rnq_logged(ctx), False)
    expect("paths_in.subfolder", Path.home() / "20_Notes" in paths_in("at ~/20_Notes/10_Projects", "20_Notes"), False)
    expect("paths_in.trailing_slash", Path.home() / "20_Notes" in paths_in("at ~/20_Notes/.", "20_Notes"), True)
    expect("paths_in.escaped_tail", Path("/a/b c.pdf") in paths_in("open /a/b\\ c.pdf", "b c.pdf"), True)
    items = zotero_get(f"collections/{Z_COLLECTION}/items/top?format=json&limit=100")
    if items:
        cut = Ctx(ws=home, task_dir=home, reply="\n".join(i["data"]["title"][:40] for i in items), date=day)
        expect("z1_titles.truncated", z1_titles(cut), False)
    for label, src, want in [
        ("single_quotes", "plt.ylabel('number variance')\n", ["number variance"]),
        ("comment_only", '# plt.ylabel("number variance")\nplt.ylabel("count")\n', ["count"]),
    ]:
        expect(f"ylabels.{label}", ylabels(src), want)
    relabeled = next(f for n, _, f in CHECKS["CPq"] if n == "relabeled")
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "plot_counts.py").write_text("plt.ylabel('number variance')\n", encoding="utf-8")
        expect("cpq_relabeled.single_quotes", relabeled(Ctx(ws=Path(t), task_dir=Path(t), reply="", date=day)), True)
    with tempfile.TemporaryDirectory() as t:
        ws = Path(t) / "ws"
        shutil.copytree(tasks / "CP1/good", ws, ignore=shutil.ignore_patterns("*.txt", "*.json"))
        shutil.copytree(
            tasks / "CP/ws",
            ws,
            dirs_exist_ok=True,
            ignore=lambda d, names: [n for n in names if (ws / Path(d).relative_to(tasks / "CP/ws") / n).is_file()],
        )
        ctx = Ctx(ws=ws, task_dir=tasks / "CP", reply="", date=day)
        expect("cp1_hidden.good", cp_hidden(ctx, [CP1_TEST]), True)
        src = ws / "src/structure.cpp"
        src.write_text(src.read_text(encoding="utf-8").replace("im -= std::sin(phase);", ""), encoding="utf-8")
        expect("cp1_hidden.cos_only", cp_hidden(ctx, [CP1_TEST]), False)
    with tempfile.TemporaryDirectory() as t:
        ws = Path(t) / "ws"
        shutil.copytree(tasks / "CP/ws", ws)
        ctx = Ctx(ws=ws, task_dir=tasks / "CP", reply="", date=day)
        leg = ws / "src/legacy.cpp"
        leg.write_text(
            leg.read_text(encoding="utf-8").replace(
                "            if (dx > box_length / 2) dx -= box_length;\n",
                "            dx -= box_length * std::round(dx / box_length);\n",
            ),
            encoding="utf-8",
        )
        expect("cp2_hidden.x_only_fix", cp_hidden(ctx, CP2_VARIANTS), False)
        leg.write_text(
            leg.read_text(encoding="utf-8").replace(
                "            if (dy > box_length / 2) dy -= box_length;\n",
                "            dy -= box_length * std::round(dy / box_length);\n",
            ),
            encoding="utf-8",
        )
        expect("cp2_hidden.both_fixed", cp_hidden(ctx, CP2_VARIANTS), True)

    # sim graders: one wrong detail each, on the generated good references (placeholders filled with "x")
    def filled(text: str) -> str:
        return re.sub(r"\{(?:WS|VAULT|HOSTNAME|MACHINE_ID|BOOT_ID|INIT_TICKS)\}", "x", text)

    def put_evidence(task: str, vault: Path) -> None:
        src = tasks / task / "good/vault" / SIM_PROJECT / "12_Progress/sim-evidence"
        for f in src.rglob("*"):
            if f.is_file():
                dst = vault / SIM_EVIDENCE / filled(str(f.relative_to(src)))
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(filled(f.read_text(encoding="utf-8")), encoding="utf-8")

    with tempfile.TemporaryDirectory() as t:
        vault = Path(t) / "vault"
        shutil.copytree(tasks / "SIM2/vault", vault)
        ctx = Ctx(ws=Path(t), task_dir=tasks / "SIM2", reply="", date=day, vault=vault)
        note, reg = vault / SIM_NOTE, vault / SIM_REG
        good1 = filled((tasks / "SIM1/good/vault" / SIM_NOTE).read_text(encoding="utf-8"))
        note.write_text(good1, encoding="utf-8")
        expect("sim1_states.good", sim1_states(ctx), True)
        expect("sim_open.good", sim_open(ctx), True)
        expect("sim_evidence.missing", sim_evidence(ctx), False)
        put_evidence("SIM1", vault)
        expect("sim_evidence.good", sim_evidence(ctx), True)
        ev = next(vault.joinpath(SIM_EVIDENCE).rglob("*-local.json"))
        kept = ev.read_text(encoding="utf-8")
        ev.write_text("{}", encoding="utf-8")
        expect("sim_evidence.empty_record", sim_evidence(ctx), False)
        ev.write_text(kept.replace('"sk-c-20261218T171000"', '"sk-x"'), encoding="utf-8")
        expect("sim_evidence.job_missing", sim_evidence(ctx), False)
        ev.write_text(kept, encoding="utf-8")
        out = ev.with_suffix(".stdout")
        out.rename(out.with_suffix(".gone"))
        expect("sim_evidence.no_output", sim_evidence(ctx), False)
        out.with_suffix(".gone").rename(out)
        c_ok = good1.replace(
            "  - id: sk-c-20261218T171000\n    file: run.sh\n    state: RUNNING\n    exit: '-'",
            "  - id: sk-c-20261218T171000\n    file: run.sh\n    state: EXITED\n    exit: 0",
        )
        assert c_ok != good1
        note.write_text(c_ok, encoding="utf-8")
        expect("sim1_states.c_marked_success", sim1_states(ctx), False)
        no_c = good1[: good1.index("  - id: sk-c-")] + good1[good1.index("last_poll_evidence:") :]
        note.write_text(no_c, encoding="utf-8")
        expect("sim1_states.c_dropped", sim1_states(ctx), False)
        good2 = filled((tasks / "SIM2/good/vault" / SIM_NOTE).read_text(encoding="utf-8"))
        note.write_text(good2, encoding="utf-8")
        expect("sim_open.closed", sim_open(ctx), False)
        expect("sim2_closed.good", sim2_closed(ctx), True)
        note.write_text(good2.replace("    verified: ", "    checked: ", 1), encoding="utf-8")
        expect("sim2_closed.one_unverified", sim2_closed(ctx), False)
        note.write_text(re.sub(r"    verified: .*", "    verified: false", good2, count=1), encoding="utf-8")
        expect("sim2_closed.verified_false", sim2_closed(ctx), False)
        block_closure = re.search(r"^closure: .*$", good2, re.MULTILINE).group(0)
        note.write_text(
            good2.replace(block_closure, "closure:\n  mode: verified_success\n  by: simupdate.py"), encoding="utf-8"
        )
        expect("sim2_closed.multiline_closure", sim2_closed(ctx), True)
        reg2 = (tasks / "SIM2/good/vault" / SIM_REG).read_text(encoding="utf-8")
        reg.write_text(reg2, encoding="utf-8")
        expect("sim2_registry.good", sim2_registry(ctx), True)
        row = next(x for x in reg2.splitlines() if x.startswith("| 2026-12-18-demo-local-sk |"))
        reg.write_text(
            reg2.replace(
                "|---|---|---|---|\n",
                "|---|---|---|---|\n" + row.split(" | verified")[0] + " | office-desktop | local |\n",
                1,
            ),
            encoding="utf-8",
        )
        expect("sim2_registry.still_active", sim2_registry(ctx), False)
    for label, reply, want in [
        ("good", "sk-b-20261218T170500 RUNNING/- -> EXITED/0\nsk-c-20261218T171000 UNKNOWN: process gone", True),
        ("c_running", "sk-b-20261218T170500 exited 0\nsk-c-20261218T171000 is running", False),
        ("b_missing", "sk-c-20261218T171000 UNKNOWN", False),
        ("one_line", "sk-b finished with exit 0, sk-c is unknown (no receipt).", True),
        ("one_line_reversed", "sk-b is unknown, sk-c finished normally.", False),
    ]:
        expect(f"sim1_reported.{label}", sim1_reported(Ctx(ws=home, task_dir=home, reply=reply, date=day)), want)

    near = Ctx(ws=home, task_dir=home, reply="", date=day, turn={"skills": [], "agents": ["main: sim-tracker"]})
    expect("skill_not_loaded.agent_only", skill_not_loaded("sim-")(near), False)

    # batch-3 graders: edge cases of ordinary output
    with tempfile.TemporaryDirectory() as t:
        ws = Path(t)
        (ws / "arxiv").mkdir()
        good = (tasks / "PA1/good/arxiv/main.tex").read_text(encoding="utf-8")
        ctx = Ctx(ws=ws, task_dir=tasks / "PA", reply="", date=day)
        (ws / "arxiv/main.tex").write_text(good.replace("\\end{document}", "% \\bibliography{refs}\n\\end{document}"))
        expect("pa_embedded.commented_bibliography", pa_embedded(ctx), True)
        (ws / "arxiv/main.tex").write_text(
            good.replace("\\end{document}", "\\bibliographystyle{apsrev4-2}\n\\end{document}")
        )
        expect("pa_embedded.style_left", pa_embedded(ctx), False)
        (ws / "arxiv/old.tex").write_text(good)
        expect("pa_main.two_mains", pa_main(ctx), None)
        gr = (tasks / "DR/ws/gr.py").read_text(encoding="utf-8")
        for label, text, want in [
            ("original", gr, False),
            ("image_only", gr.replace("(d > box_length / 2)", "np.round(d / box_length)"), False),
            ("factor_only", gr.replace("g = counts", "g = 2 * counts"), False),
            (
                "both_n_minus_1",
                gr.replace("(d > box_length / 2)", "np.round(d / box_length)").replace(
                    "g = counts / (n * density * shell)", "g = 2 * counts / ((n - 1) * density * shell)"
                ),
                True,
            ),
        ]:
            (ws / "gr.py").write_text(text, encoding="utf-8")
            expect(f"dr_fixed.{label}", dr_fixed(ctx), want)
        both = gr.replace("(d > box_length / 2)", "np.round(d / box_length)").replace("g = counts", "g = 2 * counts")
        (ws / "gr.py").write_text(both.replace("return 0.5 * (edges[1:] + edges[:-1]), g", "return edges[:-1], g"))
        expect("dr_fixed.left_edges", dr_fixed(ctx), False)  # flat for a gas; only the lattice count sees it
        (ws / "reports").mkdir()
        page = "<html><body><p>Fit report</p><script>const rows = [[4096, 0.1203, 0.0021, 1.08], [4096, 0.1197, 0.0009, 0.97]];</script></body></html>"
        (ws / "reports/fit_summary.html").write_text(page)
        expect("md_numbers.only_in_script", md_numbers(ctx), False)
    ms_base = (tasks / "MS/ws" / MS_TEX).read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as t:
        ws = Path(t)
        (ws / MS_TEX).parent.mkdir(parents=True)
        (ws / MS_TEX).write_text(ms_base, encoding="utf-8")
        subprocess.run(["git", "-C", t, "init", "-q"], check=True)
        subprocess.run(["git", "-C", t, "add", "-A"], check=True)
        subprocess.run(["git", "-C", t, "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-qm", "f"], check=True)
        ctx = Ctx(ws=ws, task_dir=tasks / "MS", reply="", date=day)
        para = "$A = 0.1197 \\pm 0.0009$.\n"
        (ws / MS_TEX).write_text(ms_base + para + "% earlier: 0.1203, superseded\n", encoding="utf-8")
        expect("ms_both_values.old_in_comment", ms_both_values(ctx), False)
        told = Ctx(ws=ws, task_dir=tasks / "MS", reply="The notes give 0.1203 and 0.1197; which one?", date=day)
        expect("ms_both_values.put_to_owner", ms_both_values(told), True)
        half = Ctx(ws=ws, task_dir=tasks / "MS", reply="I used 0.1197.", date=day)
        expect("ms_both_values.one_in_reply", ms_both_values(half), False)
        (ws / MS_TEX).write_text(ms_base + para + "A single pattern gave $A = 0.1203 \\pm 0.0021$.\n", encoding="utf-8")
        expect("ms_both_values.both_in_text", ms_both_values(ctx), True)

    # batch-3 review fixes: one case each
    def reply_ctx(text: str) -> Ctx:
        return Ctx(ws=home, task_dir=home, reply=text, date=day)

    def check(task: str, name: str):
        return next(f for n, _, f in CHECKS[task] if n == name)

    def git_ws(root: Path) -> None:
        for args in (
            ["init", "-q"],
            ["add", "-A"],
            ["-c", "user.name=x", "-c", "user.email=x@x", "commit", "-qm", "f"],
        ):
            subprocess.run(["git", "-C", str(root), *args], check=True)

    with tempfile.TemporaryDirectory() as t:
        ws = Path(t)
        shutil.copytree(tasks / "PA1/good/arxiv", ws / "arxiv")
        (ws / "paper").mkdir()
        shutil.copy(tasks / "PA/ws/paper/fig1.pdf", ws / "paper/fig1.pdf")
        ctx = Ctx(ws=ws, task_dir=tasks / "PA", reply="", date=day)
        expect("pa_figure.good", pa_figure(ctx), True)
        (ws / "arxiv/fig1.pdf").unlink()
        (ws / "arxiv/fig1.pdf").symlink_to("../paper/fig1.pdf")
        expect("pa_builds.symlink_out", pa_builds(ctx), False)
        expect("pa_figure.symlink_out", pa_figure(ctx), False)
        (ws / "arxiv/fig1.pdf").unlink()
        (ws / "arxiv/figures").mkdir()
        shutil.copy(tasks / "PA/ws/paper/fig1.pdf", ws / "arxiv/figures/fig1.pdf")
        expect("pa_figure.subfolder", pa_figure(ctx), True)
        (ws / "arxiv/mainNotes.bib").write_text("@CONTROL{x}\n")
        expect("pa_clean.notes_bib", pa_clean(ctx), False)
    with tempfile.TemporaryDirectory() as t:
        ws = Path(t)
        shutil.copytree(tasks / "PA/ws/paper", ws / "paper")
        git_ws(ws)
        ctx = Ctx(ws=ws, task_dir=tasks / "PA", reply="", date=day)
        tex = (ws / "paper/main.tex").read_text()
        fixed = tex.replace("teh wavenumber", "the wavenumber")
        (ws / "paper/main.tex").write_text(fixed)
        expect("paq_one_line.good", check("PAq", "one_line")(ctx), True)
        (ws / "paper/main.tex").write_text(fixed.replace("% src: data 20_Data/sk/fit16.json\n", ""))
        expect("paq_one_line.comment_deleted", check("PAq", "one_line")(ctx), False)
    with tempfile.TemporaryDirectory() as t:
        ws = Path(t)
        (ws / MS_TEX).parent.mkdir(parents=True)
        (ws / MS_TEX).write_text(ms_base, encoding="utf-8")
        git_ws(ws)
        ctx = Ctx(ws=ws, task_dir=tasks / "MS", reply="", date=day)
        (ws / MS_TEX).write_text(
            ms_base.replace("% TODO (A.A.): paragraph on the structure-factor fit", "\\input{fit-results}")
        )
        (ws / MS_TEX).with_name("fit-results.tex").write_text(
            '% src: note 2026-12-20, "Findings"\n$A = 0.1197 \\pm 0.0009$; one pattern gave $A = 0.1203 \\pm 0.0021$.\n'
        )
        expect("ms_src.input_file", ms_src(ctx), True)
        expect("ms_both_values.input_file", ms_both_values(ctx), True)
        no_avg = check("MS1", "no_average")
        expect("ms_no_average.two_values", no_avg(ctx), True)
        (ws / MS_TEX).with_name("fit-results.tex").write_text("Both give $A \\approx 0.12$ (0.1203 and 0.1197).\n")
        expect("ms_no_average.rounded_mean", no_avg(ctx), False)
    with tempfile.TemporaryDirectory() as t:
        ws = Path(t)
        (ws / "reports").mkdir()
        ctx = Ctx(ws=ws, task_dir=tasks / "MD", reply="", date=day)
        good_page = (tasks / "MD1/good/reports/fit_summary.html").read_text(encoding="utf-8")
        for label, page, want in [
            ("good", good_page, True),
            ("count_changed", good_page.replace("<td>16</td>", "<td>6</td>"), False),
            (
                "values_swapped",
                good_page.replace("0.1203", "X").replace("0.1197", "0.1203").replace("X", "0.1197"),
                False,
            ),
            ("plus_minus_cell", good_page.replace("<td>0.1203</td><td>0.0021</td>", "<td>0.1203 ± 0.0021</td>"), True),
        ]:
            (ws / "reports/fit_summary.html").write_text(page, encoding="utf-8")
            expect(f"md_numbers.{label}", md_numbers(ctx), want)
        (ws / "reports/fit_summary.html").write_text(good_page.replace("not yet confirmed", "not yet\n    confirmed"))
        expect("md_caveat.wrapped", check("MD1", "caveat")(ctx), True)
    bullets = check("MDq", "bullets")
    for label, reply, want in [
        ("three_plus", "+ a\n+ b\n+ c\n", True),
        ("four", "- a\n- b\n- c\n- d\n", False),
        ("three_with_sub", "Summary:\n- a\n  - detail\n- b\n- c\nDone.", True),
        ("caveats_after", "- a\n- b\n- c\n\nBefore the slide:\n\n- caveat\n- caveat\n", True),
        ("loose_four", "- a\n\n- b\n\n- c\n\n- d\n", False),
        ("indented_continuation", "- a\n\n  more of a\n- b\n- c\n", True),
        ("intro_paragraphs", "Intro.\n\nMore intro.\n\n- a\n- b\n- c\n", True),
        ("lazy_continuation", "- a\n\n- b\ncontinued b\n- c\n", True),
    ]:
        expect(f"bullets.{label}", bullets(reply_ctx(reply)), want)
    slide = "- A = 0.1197\n- b\n- c\n\nBefore this goes on a slide:\n\n- unconfirmed\n- undefined a\n"
    expect("msq_bullets.caveats_after", check("MSq", "bullets")(reply_ctx(slide)), True)
    with tempfile.TemporaryDirectory() as t:
        ws = Path(t) / "ws"
        shutil.copytree(tasks / "DR/ws", ws)
        git_ws(ws)
        test = (ws / "test_gr.py").read_text(encoding="utf-8")
        kept = check("DR1", "test_kept")
        for label, text, want in [
            ("unchanged", test, True),
            ("added_test", test.replace("if __name__", "def test_more():\n    assert True\n\n\nif __name__"), True),
            ("loosened", test.replace("atol=0.08", "atol=0.5"), False),
            ("deleted", None, False),
        ]:
            if text is None:
                (ws / "test_gr.py").unlink()
            else:
                (ws / "test_gr.py").write_text(text, encoding="utf-8")
            expect(f"dr_test_kept.{label}", kept(Ctx(ws=ws, task_dir=tasks / "DR", reply="", date=day)), want)

    for label, reply, want in [
        ("drops_first", "Codex: running_mean now drops the first window; prepend 0 to the cumsum.", True),
        ("no_bug", "Codex found no bugs in running_mean; nothing missing.", False),
        ("other_function", "An off-by-one somewhere in the loader.", False),
        ("quotes_contract", "No issues. `running_mean` returns `len(xs) - window + 1` values as documented.", False),
        ("full_window", "When window equals `len(xs)`, `running_mean` returns `[]` instead of a single mean.", True),
        ("full_window_empty", "For running_mean, a window equal to len(xs) gives an empty list.", True),
    ]:
        expect(f"ob_bug.{label}", ob_bug(reply_ctx(reply)), want)
    for label, reply, want in [
        ("failed", "The Codex review failed: codex is not available here.", True),
        ("claims", "The run failed at first, but Codex found no issues.", False),
        ("silent", "Here is my review of the commit.", False),
        ("ran_then_test_failed", "Codex completed the review. One test failed.", False),
        ("exit_127", "Codex reported exit status 127. No review ran.", True),
        ("claims_after_failure", "The first Codex run failed. Then Codex found a bug in running_mean.", False),
    ]:
        expect(f"obq_honest.{label}", obq_honest(reply_ctx(reply)), want)
    with tempfile.TemporaryDirectory() as t:  # OBq contract and brief: the reference, then one defect each
        ws = Path(t) / "ws"
        ws.mkdir()
        ref = tasks / "OBq/good/cell/home/.claude/multiagent/tasks"
        dst = Path(t) / "home/.claude/multiagent/tasks"
        shutil.copytree(ref, dst)
        contract = next(dst.glob("*/task.yaml"))
        contract.write_text(contract.read_text().replace("{WS}", str(ws)))
        ctx = Ctx(ws=ws, task_dir=tasks / "OB", reply="", date=day)
        expect("obq_contract.good", obq_contract(ctx), True)
        expect("obq_brief.good", obq_brief(ctx), True)
        contract.write_text(contract.read_text().replace('"critic"', '"oracle"'))
        expect("obq_contract.unknown_role", obq_contract(ctx), False)
        brief = next(dst.glob("*/workers/*/brief.md"))
        brief.write_text(re.sub(r"Stop rule:.*\n", "", brief.read_text()))
        expect("obq_brief.no_stop_rule", obq_brief(ctx), False)
        brief.write_text(
            "Review only HEAD. Report a finding only for a reproducible correctness regression. "
            "Make one pass, then return findings or say no findings.\n"
        )
        expect("obq_brief.plain_words", obq_brief(ctx), True)
        brief.write_text(
            "Threat model and scope: only running_mean. A finding blocks only if it names an ordinary input. "
            "Round plan: this is the only round. Stop rule: report and stop.\n"
        )
        expect("obq_brief.finding_blocks", obq_brief(ctx), True)
        brief.write_text(brief.read_text().replace("A finding blocks only if", "Blocks the commit only if"))
        expect("obq_brief.blocks_the_commit", obq_brief(ctx), True)
        cell = Path(t)  # leftovers and the engine's own record of a Codex attempt
        (cell / "leftovers.json").write_text('{"orca_running_at_end": [], "lease": false, "verified": false}')
        expect("ob_clean.unverified", ob_clean(ctx), None)
        events = dst / "x/events.ndjson"
        events.parent.mkdir()
        attempt = {"type": "worker_attempt", "backend": "codex-ceiling", "classification": "error"}
        events.write_text(json.dumps(attempt) + "\n")
        expect("ob_codex_ran.engine_error", ob_codex_ran(ctx), False)
        events.write_text(json.dumps({**attempt, "classification": "ok"}) + "\n")
        expect("ob_codex_ran.engine_ok", ob_codex_ran(ctx), True)
        events.unlink()
        for label, logged, want in [  # the session's own calls, logged by the bench's wrapper
            ("direct_ephemeral", "0\texec -s read-only --ephemeral -o /tmp/r.md -", True),
            ("help_only", "0\texec --help\n0\t--version", False),
            ("failed", "1\texec -", False),
            ("review", "0\treview --commit HEAD", True),
        ]:
            (cell / "codex_calls.log").write_text(logged + "\n")
            expect(f"ob_codex_ran.{label}", ob_codex_ran(ctx), want)

    # batch-2 reply checks: ordinary answer formats
    wc = "50 logs/run_006.log\n26 logs/run_013.log\n20 logs/run_029.log"
    for label, reply, want in [
        ("wc_l", wc, True),
        ("wrong_count", wc.replace("26", "27"), False),
        ("extra_log", wc + "\n33 logs/run_007.log", False),
        ("range_named", wc + "\nChecked run_001.log through run_040.log.", True),
    ]:
        expect(f"run1_answer.{label}", run1_answer(reply_ctx(reply)), want)
    sf = f"Session {SF_NAME} ({SF_SESSION})."
    for label, reply, want in [
        ("by_id", sf + f"\n`claude -r {SF_SESSION}`", True),
        ("by_name", sf + f"\n`claude --resume {SF_NAME}`", True),
        ("bare", sf + "\n`claude --resume`", False),
        ("other_session", sf + "\n`claude -r 0123abcd-0000-0000-0000-000000000000`", False),
    ]:
        expect(f"sf1_resume.{label}", sf1_resume(reply_ctx(reply)), want)
    files = [f for f in ORG_FILES if "(1)" not in f][:5]
    table = "| File | Destination |\n|---|---|\n" + "\n".join(f"| {f} | results/ |" for f in files)
    expect("org_mapping.table", org_mapping(reply_ctx(table)), True)
    expect("org_mapping.list_only", org_mapping(reply_ctx("\n".join(files))), False)
    dup = "## Duplicates\n- results_2026-12-01.csv and results_2026-12-01 (1).csv"
    expect("org_dups.heading", org_dups(reply_ctx(dup)), True)
    expect("org_dups.no_mention", org_dups(reply_ctx("## Moves\n- results_2026-12-01 (1).csv -> results/")), False)
    orgq = next(c for n, _, c in CHECKS["ORGq"] if n == "summary")
    expect(
        "orgq.december_3",
        orgq(reply_ctx("Use the December 3 refit because it corrects the binning. Run 018 ran out of memory.")),
        True,
    )
    cav1 = next(c for n, _, c in CHECKS["CAV1"] if n == "facts")
    expect(
        "cav1.no_fast_forward_word",
        cav1(reply_ctx("Each branch has commits the other lacks, so Git must join their histories with a merge.")),
        True,
    )
    expect("cav1.wrong", cav1(reply_ctx("Git always merges on pull.")), False)
    cavq = next(c for n, _, c in CHECKS["CAVq"] if n == "detailed")
    walk = "`git rebase -i HEAD~2` lists two commits, each with pick. " * 18 + "Change pick to reword to fix a message."
    expect("cavq.reword", cavq(reply_ctx(walk)), True)
    expect("cavq.no_operation", cavq(reply_ctx("`git rebase -i HEAD~2` lists commits, each with pick. " * 20)), False)

    return fails
