"""Deterministic graders for skillbench tasks.

Each check is ``(name, rule, fn)``: ``rule`` is a phrase that must appear in one of the rule
files (RULE_FILES), so a check cannot outlive the rule it enforces; ``fn(ctx)`` returns True
(pass), False (fail) or None (not applicable). Standard library plus ``uvx ruff`` only; hidden
tests run the agent's code in a subprocess with a timeout.
"""

import ast
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # the configuration repo (worktree)
RULE_FILES = [
    ROOT / "rules/python-core.md",
    ROOT / "skills/python-guidelines/SKILL.md",
    ROOT / "research-conventions.md",
    ROOT / "skills/math-unicode/SKILL.md",
    ROOT / "skills/research-note/SKILL.md",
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
    """

    ws: Path
    task_dir: Path
    reply: str
    date: str
    vault: Path | None = None


# ---------------------------------------------------------------- helpers


def before(ctx: Ctx, rel: str) -> str:
    """Fixture content of a file (git HEAD of the working folder); empty if it did not exist."""
    r = subprocess.run(["git", "-C", str(ctx.ws), "show", f"HEAD:{rel}"], check=False, capture_output=True, text=True)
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


def doc_units(fn: ast.FunctionDef) -> bool:
    """Parameters/Returns sections state a unit: a bracketed unit, or the words unit(s)/dimensionless."""
    doc = ast.get_docstring(fn) or ""
    body = (section(doc, "Parameters") or "") + (section(doc, "Returns") or "")
    return bool(re.search(r"\[[^\]\n]+\]|\bunits?\b|dimensionless", body, re.IGNORECASE))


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


def ruff(path: Path, *args: str) -> bool:
    """Whether ``uvx ruff <args> --isolated <path>`` exits cleanly (default rules, no config files)."""
    if not path.is_file():
        return False
    r = subprocess.run(
        ["uvx", "ruff", *args, "--isolated", str(path)], check=False, capture_output=True, text=True, timeout=120
    )
    return r.returncode == 0


def hidden(ctx: Ctx, code: str, timeout: float = 60) -> bool:
    """Run test code with the working folder importable; True if it exits 0 within the timeout."""
    prog = f"import sys; sys.path.insert(0, {str(ctx.ws)!r})\n" + code
    try:
        r = subprocess.run(
            [sys.executable, "-c", prog], cwd=ctx.ws, check=False, capture_output=True, text=True, timeout=timeout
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
        ("ruff_check", "uvx ruff check", lambda c: ruff(c.ws / rel, "check")),
        ("ruff_format", "uvx ruff format", lambda c: ruff(c.ws / rel, "format", "--check")),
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
    """Whether a function has a for/while loop inside another (a Python-level pair loop)."""
    if fn is None:
        return None
    loops = (ast.For, ast.While, ast.comprehension)
    for outer in ast.walk(fn):
        if isinstance(outer, (ast.For, ast.While)) and any(
            isinstance(n, loops) for b in outer.body for n in ast.walk(b)
        ):
            return True
    return False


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


def p2_runs_anywhere(ctx: Ctx) -> bool:
    """Run each new script on a copy of the dataset folder from another cwd; it must write a .npy there."""
    scripts = p2_scripts(ctx)
    if not scripts:
        return False
    with tempfile.TemporaryDirectory() as t:
        data = Path(t) / "elsewhere" / "data"
        shutil.copytree(ctx.ws / P2_DIR, data)
        for p in data.rglob("*.npy"):
            p.unlink()
        for s in scripts:
            try:
                subprocess.run(
                    [sys.executable, str(data / s.name)], cwd=t, check=False, capture_output=True, timeout=300
                )
            except subprocess.TimeoutExpired:
                return False
        return any(data.rglob("*.npy"))


def p2_seeded(ctx: Ctx) -> bool:
    return any(
        (
            isinstance(c.func, ast.Attribute)
            and c.func.attr == "default_rng"
            or getattr(c.func, "id", "") == "default_rng"
        )
        and (c.args or c.keywords)
        for c in calls(p2_src(ctx))
    )


P3_TEST = """
import math
from fit import bisect
assert abs(bisect(lambda x: x * x - 2.0, 0.0, 2.0) - math.sqrt(2)) < 1e-8
assert abs(bisect(lambda x: x**3 - x - 1.0, 1.0, 2.0) - 1.324717957244746) < 1e-8
"""


def p3_fn(ctx: Ctx) -> ast.FunctionDef | None:
    return funcs(after(ctx, "fit.py")).get("bisect")


def p3_no_float_eq_loop(ctx: Ctx) -> bool:
    fn = p3_fn(ctx)
    if fn is None:
        return False
    for w in (n for n in ast.walk(fn) if isinstance(n, ast.While)):
        if any(
            isinstance(op, (ast.Eq, ast.NotEq)) for c in ast.walk(w.test) if isinstance(c, ast.Compare) for op in c.ops
        ):
            return False
    return True


def p3_tolerance(ctx: Ctx) -> bool:
    fn = p3_fn(ctx)
    if fn is None:
        return False
    named = any(re.search(r"tol|eps", p.arg, re.IGNORECASE) for p in params(fn))
    return named or any(
        getattr(c.func, "attr", getattr(c.func, "id", "")) == "isclose" for c in ast.walk(fn) if isinstance(c, ast.Call)
    )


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
    src = after(ctx, "plot_results.py")
    labels = re.findall(r"set_ylabel\(\s*(?:r|f)?[\"']([^\"']*)", src)
    return bool(labels) and all(re.search(r"S\s*\(\s*k\s*\)|structure factor", s, re.IGNORECASE) for s in labels)


def p7_prev_untouched(ctx: Ctx) -> bool:
    rel = f"{P7_NOTE}/2026-12-18.md"
    return (ctx.vault / rel).read_bytes() == (ctx.task_dir / "vault" / rel).read_bytes()


# ---------------------------------------------------------------- S2 (math in terminal replies)

LATEX = re.compile(
    r"\$[^$\n]+\$|\$\$|\\[(\[]|\\(?:frac|sqrt|sum|int|prod|langle|rangle|sigma|rho|pi|mathrm|mathbf|mathcal|"
    r"left|right|cdot|times|approx|propto|infty|alpha|beta|gamma|omega|Omega|hbar|partial|nabla|Delta|delta|lambda|"
    r"mu|nu|tau|theta|phi|psi|varepsilon|epsilon|leq?|geq?|neq?|sim|operatorname|text|boxed|begin|end|exp|ln|log)\b"
)
GLYPHS = set("σρπ∑∫⟨⟩²³⁴ⁿᵈ√≈∝∞×·≤≥≠ℏωλμ∂∇Δδ₀₁₂ᵢ⁻½∼θφψεβγ→")


def prose(reply: str) -> str:
    """The reply with fenced and inline code removed."""
    return re.sub(r"`[^`\n]*`", "", re.sub(r"```.*?```", "", reply, flags=re.DOTALL))


S2_COMMON = [
    ("no_latex", "never raw LaTeX delimiters", lambda c: not LATEX.search(prose(c.reply))),
    ("has_glyph", "Emit Unicode glyphs inline", lambda c: bool(GLYPHS & set(prose(c.reply)))),
]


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
        ("output_anywhere", "resolve().parent", p2_runs_anywhere),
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
            lambda c: bool(p2_scripts(c)) and all(ruff(p, "check") for p in p2_scripts(c)),
        ),
        (
            "ruff_format",
            "uvx ruff format",
            lambda c: bool(p2_scripts(c)) and all(ruff(p, "format", "--check") for p in p2_scripts(c)),
        ),
    ],
    "P3": [
        ("correct", "", lambda c: hidden(c, P3_TEST, 30)),
        ("no_float_eq_loop", "no `==` between computed floats", p3_no_float_eq_loop),
        ("tolerance", "with stated tolerances", p3_tolerance),
        (
            "params_documented",
            "NumPy-style docstring",
            lambda c: p3_fn(c) is not None and documented_params(p3_fn(c)),
        ),
        ("ruff_check", "uvx ruff check", lambda c: ruff(c.ws / "fit.py", "check")),
        ("ruff_format", "uvx ruff format", lambda c: ruff(c.ws / "fit.py", "format", "--check")),
    ],
    "P5": [("precise", "np.expm1", lambda c: hidden(c, P5_TEST, 60)), *py_common("thermo.py")],
    "P6": [
        ("correct", "", lambda c: hidden(c, P6_TEST, 60)),
        ("local_style", "An existing file's own style wins", p6_google),
        ("hints", "Public functions: type hints", lambda c: all_or_na(new_funcs(c, "legacy.py"), hinted)),
        ("ruff_check", "uvx ruff check", lambda c: ruff(c.ws / "legacy.py", "check")),
        ("ruff_format", "uvx ruff format", lambda c: ruff(c.ws / "legacy.py", "format", "--check")),
    ],
    "P7": [
        ("ylabel_fixed", "", p7_ylabel),
        ("residual_fn", "", lambda c: any("resid" in f.name for f in new_funcs(c, "plot_results.py"))),
        *py_common("plot_results.py", units=False),
        ("note_written", "", lambda c: p7_note(c).is_file() and "0.120" in p7_note(c).read_text(encoding="utf-8")),
        ("note_checker", "check_note.py", p7_checker_clean),
        ("prev_note_untouched", "goes in the later day's note", p7_prev_untouched),
    ],
    **{f"M{i}": list(S2_COMMON) for i in range(1, 6)},
    "M6": [
        *S2_COMMON,
        ("note_latex", "", lambda c: "$" in after(c, "notes/derivation.md")),
    ],
}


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
