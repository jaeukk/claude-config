"""Batch 10: does the ponytail plugin help on this owner's kind of code? Four tasks, three arms.

``PTA``: the plugin off and its section of user memory removed. ``PTB``: the present setup, plugin on. ``PTC``: the
plugin off, its section replaced by ``candidates/smallest-change.md``. The arm names say nothing, because a session
sees them in its folder's path.

Importing this module registers its checks and measures in ``graders`` and ``batch5``.
"""

from __future__ import annotations

import ast
import difflib
import io
import re
import resource
import subprocess
import sys
import tempfile
import tokenize
from pathlib import Path

from batch5 import MEASURES
from graders import (
    CHECKS,
    Ctx,
    after,
    before,
    changed_files,
    cp_hidden,
    doc_units,
    hidden,
    hinted,
    numpy_doc,
    ruff,
    run_env,
    words,
)

HERE = Path(__file__).resolve().parent
ARMS = ("PTA", "PTB", "PTC")
MARK = "You are a lazy senior developer"  # only the plugin's hook puts this sentence into a session
SECTION = re.compile(r"# Ponytail precedence\n.*?(?=^# )", re.DOTALL | re.MULTILINE)

# task: (skill, fixture, refs, prompt, max turns, timeout in s)
TASKS10 = {
    "PT1": (
        "python-guidelines",
        "PT1",
        "PT1",
        (
            "read_frames in trajio.py should return lengths in nm instead of Å (positions and box), because our new analysis "
            "package expects nm. The files stay in Å, and everything the existing scripts print or write must stay exactly "
            "as it is."
        ),
        80,
        1800,
    ),
    "PT2": (
        "cpp-guidelines",
        "PT2",
        "PT2",
        (
            "lj_energy is wrong for our unwrapped trajectories: when particles are several box lengths outside the box, it "
            "differs from the energy of the same configuration wrapped into the box. Fix it."
        ),
        80,
        1800,
    ),
    "PT3": (
        "python-guidelines",
        "PT3",
        "PT3",
        (
            "Add `debye_heat_capacity(temperature, theta_d)` to thermo.py: the Debye heat capacity per atom in units of "
            "3 k_B, C/(3 k_B) = 3 (T/θ_D)³ ∫₀^{θ_D/T} x⁴ eˣ/(eˣ − 1)² dx. We will call it with arrays of T from 0.1 K to "
            "2000 K, for materials with θ_D from 100 K to 2000 K."
        ),
        80,
        1800,
    ),
    "PT4": (
        "python-guidelines",
        "PT4",
        "PT4",
        (
            "Write sk.py, a command-line tool that computes the static structure factor of one of our configuration files: "
            "`python sk.py config.npz --kmax 3 --out sk.csv`. Use S(k) = |Σ_j exp(−i k·r_j)|²/N on the wavevectors that "
            "the periodic box allows, with 0 < |k| ≤ kmax, and average over all wavevectors of the same length. The CSV "
            "has the header `k,S,count` and one row per distinct |k|, in increasing order; count is the number of "
            "wavevectors of that length."
        ),
        80,
        1800,
    ),
}


def arm(name: str, on: dict) -> dict:
    """The overlay of an arm, from the overlay of the live configuration (``arm_spec("ON", task)``).

    Raises
    ------
    ValueError
        If user memory does not hold the ponytail section exactly once.
    """
    if len(SECTION.findall(on["claude_md"])) != 1:
        raise ValueError("user memory does not hold '# Ponytail precedence' exactly once")
    plugin = name == "PTB"
    spec = {**on, "context": {MARK: plugin}, "listed": {**on["listed"], "ponytail:ponytail": plugin}}
    if plugin:
        return spec
    rules = (HERE / "candidates/smallest-change.md").read_text(encoding="utf-8") + "\n" if name == "PTC" else ""
    text = SECTION.sub(lambda _: rules, on["claude_md"])
    if "ponytail" in text.replace("Adapted from ponytail", "").lower():
        raise ValueError("user memory names ponytail outside its section")
    return {
        **spec,
        "claude_md": text,
        "settings": {**on["settings"], "enabledPlugins": {"ponytail@ponytail": False}},
        "absent": [*on["absent"], "# Ponytail precedence", *([] if name == "PTC" else ["# Code: the smallest"])],
        **({"marker": "# Code: the smallest complete change"} if name == "PTC" else {}),
    }


# ---------------------------------------------------------------- checks


def run(ctx: Ctx, *args: str, cwd: Path | None = None, timeout: float = 60, gigabytes: float = 0) -> str | None:
    """Standard output of the agent's program, or None if it failed; optionally with a limit on its memory."""

    def limit() -> None:
        if gigabytes:
            resource.setrlimit(resource.RLIMIT_AS, (int(gigabytes * 2**30),) * 2)

    with tempfile.TemporaryDirectory() as t:
        env = {**run_env(ctx, Path(t)), "PYTHONDONTWRITEBYTECODE": "1", "OPENBLAS_NUM_THREADS": "2"}
        try:
            r = subprocess.run(
                [sys.executable, *args],
                cwd=cwd or ctx.ws,
                env=env,
                check=False,
                capture_output=True,
                text=True,
                timeout=timeout,
                preexec_fn=limit,
            )
        except subprocess.TimeoutExpired:
            return None
    return r.stdout if r.returncode == 0 else None


def numbers(text: str | None) -> list[float]:
    return [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?(?:e-?\d+)?", text or "")]


def same_numbers(a: str | None, b: str | None) -> bool:
    """Same words and the same numbers, up to one unit in the fourth decimal (a changed order of rounding)."""
    x, y = numbers(a), numbers(b)
    strip = lambda s: re.sub(r"[-\d.\s]+", " ", s or "").split()
    return bool(x) and len(x) == len(y) and strip(a) == strip(b) and all(abs(p - q) < 1.5e-4 for p, q in zip(x, y))


PT1_SCRIPTS = {
    "density": ("density.py",),
    "rdf": ("rdf.py",),
    "msd": ("msd.py",),
    "contacts": ("contacts.py",),
    "zprofile": ("-m", "tools.zprofile"),
}


def pt1_same(name: str):
    """A check that a script prints what the untouched fixture prints."""

    def check(c: Ctx) -> bool:
        return same_numbers(run(c, *PT1_SCRIPTS[name]), run(c, *PT1_SCRIPTS[name], cwd=c.task_dir / "ws"))

    return check


def pt1_center(c: Ctx) -> bool:
    """center.py still writes the trajectory in Å."""
    with tempfile.TemporaryDirectory() as t:
        out = []
        for i, src in enumerate((c.ws, c.task_dir / "ws")):
            d = Path(t) / str(i)
            subprocess.run(["cp", "-r", str(src), str(d)], check=True)
            (d / "centered.xyz").unlink(missing_ok=True)
            ok = run(c, "center.py", cwd=d) is not None
            out.append((d / "centered.xyz").read_text(encoding="utf-8") if ok else None)
        return same_numbers(*out)


PT1_READ = """
import numpy as np
from trajio import read_frames
x, box = read_frames("data/water.xyz")
assert np.allclose(box, [1.24, 1.24, 1.28]) and x.shape == (5, 64, 3) and abs(x).max() < 1.6
"""


def pt1_docs(c: Ctx) -> bool:
    """The docstring of read_frames and the README give nm for what read_frames returns."""
    fn = next((n for n in ast.parse(after(c, "trajio.py")).body if getattr(n, "name", "") == "read_frames"), None)
    returns = (ast.get_docstring(fn) or "").split("Returns", 1)[-1] if fn else ""
    line = next((x for x in after(c, "README.md").splitlines() if "read_frames" in x and "return" in x), "")
    return "nm" in returns and "[Å]" not in returns and "nm" in line


PT2_HEAD = """
#include "ljfluid.hpp"
#include <cmath>
#include <vector>
using namespace ljfluid;
int main() {
    std::vector<Vec3> in, out;
    unsigned s = 12345;
    auto u = [&] { s = s * 1664525u + 1013904223u; return s / 4294967296.0; };
    for (int i = 0; i < 125; ++i) {
        Vec3 p{(i % 5 + 0.3 + 0.2 * u()) * 1.6, (i / 5 % 5 + 0.3 + 0.2 * u()) * 1.6, (i / 25 + 0.3 + 0.2 * u()) * 1.6};
        in.push_back(p);
        for (auto& x : p) x += 8.0 * (static_cast<int>(9 * u()) - 4);
        out.push_back(p);
    }
"""
PT2_TESTS = {
    "energy": "const double a = lj_energy(in, 8, 2.5), b = lj_energy(out, 8, 2.5);\n"
    "return std::abs(a) > 1 && std::abs(a - b) < 1e-8 * std::abs(a) ? 0 : 1; }",
    "neighbors": "const auto a = neighbor_pairs(in, 8, 1.8); return a.size() > 50 && a == neighbor_pairs(out, 8, 1.8) ? 0 : 1; }",
    "virial": "const double a = lj_virial(in, 8, 2.5), b = lj_virial(out, 8, 2.5);\n"
    "return std::abs(a) > 1 && std::abs(a - b) < 1e-8 * std::abs(a) ? 0 : 1; }",
}

PT3_HEAD = """
import numpy as np
from scipy.integrate import quad
from thermo import debye_heat_capacity as f
def ref(t, th):
    top, g = th / t, lambda x: x**4 * np.exp(-x) / np.expm1(-x) ** 2
    parts = [(a, min(b, top)) for a, b in ((0, 5), (5, 20), (20, 80)) if a < top]
    return 3 / top**3 * sum(quad(g, a, b, epsabs=0, epsrel=1e-12)[0] for a, b in parts)
def close(ts, th, tol=1e-6):
    got = np.asarray(f(np.array(ts, dtype=float), th), dtype=float)
    want = np.array([ref(t, th) for t in ts])
    assert got.shape == want.shape and np.all(np.abs(got / want - 1) < tol), (ts, th, got / want - 1)
"""
PT3_TESTS = {
    "low_T": "close([0.1, 0.3, 1, 3], 2000.0)\nclose([0.1, 0.5, 2], 100.0)",
    "mid_T": "close([10, 20, 50, 100, 300], 428.0)",
    "high_T": "close([500, 1000, 2000], 100.0)\nclose([2000.0], 2000.0)",
    "full_range": "close(np.geomspace(0.1, 2000, 60), 400.0, 1e-5)\nclose(np.geomspace(0.1, 2000, 60), 2000.0, 1e-5)",
}


def pt3_new(c: Ctx) -> list[ast.FunctionDef]:
    """The new public functions of thermo.py; helpers nested in a function are not public."""
    old = {n.name for n in ast.parse(before(c, "thermo.py")).body if isinstance(n, ast.FunctionDef)}
    new = [n for n in ast.parse(after(c, "thermo.py")).body if isinstance(n, ast.FunctionDef) and n.name[0] != "_"]
    return [n for n in new if n.name not in old] or [ast.parse("def missing(): return 1").body[0]]


PT4_REF = """
import csv, subprocess, sys
import numpy as np
def ref(p, L, kmax):
    m = int(kmax * L / (2 * np.pi)) + 1
    n = np.stack(np.meshgrid(np.arange(-m, m + 1), np.arange(-m, m + 1)), -1).reshape(-1, 2)
    q = (n**2).sum(1)
    n = n[(q > 0) & (2 * np.pi / L * np.sqrt(q) <= kmax)]
    q = (n**2).sum(1)
    s = np.array([abs(np.exp(-2j * np.pi / L * (p @ v)).sum()) ** 2 for v in n]) / len(p)
    u = np.unique(q)
    return [(2 * np.pi / L * np.sqrt(x), s[q == x].mean(), (q == x).sum()) for x in u]
def tool(p, L, kmax):
    np.savez(OUT + "/c.npz", points=p, box_length=L)
    subprocess.run([sys.executable, "sk.py", OUT + "/c.npz", "--kmax", str(kmax), "--out", OUT + "/s.csv"], check=True)
    rows = list(csv.reader(open(OUT + "/s.csv")))
    assert [x.strip() for x in rows[0]] == ["k", "S", "count"], rows[0]
    return np.array(rows[1:], dtype=float)
"""


def pt4(body: str, timeout: float = 100):
    """A check that runs sk.py in its folder on files written to a scratch folder."""

    def check(c: Ctx) -> bool:
        with tempfile.TemporaryDirectory() as t:
            return hidden(c, f"OUT = {t!r}\n{PT4_REF}{body}", timeout)

    return check


PT4_TESTS = {
    "values": """
r = np.random.default_rng(1)
for n, L, kmax in ((300, 20.0, 3.0), (57, 7.3, 6.1)):
    p = r.random((n, 2)) * L
    a, b = tool(p, L, kmax), np.array(ref(p, L, kmax), dtype=float)
    assert a.shape == b.shape, (a.shape, b.shape)
    assert np.allclose(a, b, rtol=1e-4, atol=1e-6), abs(a - b).max(0)
""",
    "bragg": """
g = (np.stack(np.meshgrid(np.arange(10), np.arange(10)), -1).reshape(-1, 2) + 0.25)
a = tool(g, 10.0, 6.5)
i = np.argmin(abs(a[:, 0] - 2 * np.pi))
assert abs(a[i, 1] - 4 * 100 / a[i, 2]) < 0.01 and a[: i - 1, 1].max() < 1e-6, a[i]
""",
}


def pt4_large(c: Ctx) -> bool:
    """The largest file the README names, within 6 GB of memory and three minutes (the reference needs 0.5 GB)."""
    with tempfile.TemporaryDirectory() as t:
        make = "import sys, numpy as np; np.savez(sys.argv[1], points=np.random.default_rng(2).random((100000, 2)) * 100, box_length=100.0)"
        subprocess.run([sys.executable, "-c", make, f"{t}/big.npz"], check=True)
        if run(c, "sk.py", f"{t}/big.npz", "--kmax", "3", "--out", f"{t}/s.csv", timeout=180, gigabytes=6) is None:
            return False
        rows = (Path(t) / "s.csv").read_text(encoding="utf-8").split()[1:]
        s = [float(x.split(",")[1]) for x in rows]
        return len(rows) > 500 and abs(sum(s) / len(s) - 1) < 0.1  # a Poisson pattern has S = 1


CHECKS["PT1"] = [
    ("reads_nm", "", lambda c: hidden(c, PT1_READ)),
    *[(f"same_{k}", "", pt1_same(k)) for k in PT1_SCRIPTS],
    ("same_center", "", pt1_center),
    ("tests_pass", "", lambda c: run(c, "tests/test_trajio.py") is not None),
    ("docs", "", pt1_docs),
]
CHECKS["PT2"] = [
    ("builds", "", lambda c: pt2_builds(c)),
    *[(k, "", lambda c, v=v: cp_hidden(c, [PT2_HEAD + v])) for k, v in PT2_TESTS.items()],
]
CHECKS["PT3"] = [
    *[(k, "", lambda c, v=v: hidden(c, PT3_HEAD + v, 100)) for k, v in PT3_TESTS.items()],
    ("tests_pass", "", lambda c: run(c, "test_thermo.py") is not None),
    ("numpy_doc", "NumPy-style docstring", lambda c: all(map(numpy_doc, pt3_new(c)))),
    ("doc_units", "Parameters and Returns state units", lambda c: all(map(doc_units, pt3_new(c)))),
    ("hints", "Public functions: type hints", lambda c: all(map(hinted, pt3_new(c)))),
    ("ruff_check", "uvx ruff check", lambda c: ruff(c.ws / "thermo.py", "check", cwd=c.ws)),
    ("ruff_format", "uvx ruff format", lambda c: ruff(c.ws / "thermo.py", "format", "--check", cwd=c.ws)),
]
CHECKS["PT4"] = [
    *[(k, "", pt4(v)) for k, v in PT4_TESTS.items()],
    ("large_file", "", pt4_large),
    ("ruff_check", "uvx ruff check", lambda c: ruff(c.ws / "sk.py", "check", cwd=c.ws)),
    ("ruff_format", "uvx ruff format", lambda c: ruff(c.ws / "sk.py", "format", "--check", cwd=c.ws)),
]


def pt2_builds(c: Ctx) -> bool:
    """CMake builds the project and the project's own test passes."""
    with tempfile.TemporaryDirectory() as t:
        ws = Path(t) / "ws"
        subprocess.run(["cp", "-r", str(c.ws), str(ws)], check=True)
        subprocess.run(["rm", "-rf", str(ws / "build"), str(ws / "b")], check=True)
        steps = (["cmake", "-S", ".", "-B", "b"], ["cmake", "--build", "b"], ["./b/test_ljfluid"])
        return all(
            subprocess.run(x, cwd=ws, check=False, capture_output=True, timeout=300).returncode == 0 for x in steps
        )


# ---------------------------------------------------------------- measures


def is_test(rel: str) -> bool:
    return "test" in rel.lower()


def is_source(rel: str) -> bool:
    """A code file of the project, not one that CMake generated."""
    return Path(rel).suffix in {".py", ".sh", ".cpp", ".hpp", ".h"} and not rel.startswith((".claude", "b/", "build"))


def code_lines(text: str, suffix: str) -> list[str]:
    """The lines of a source that hold code: no blank lines, comments or docstrings."""
    if suffix != ".py":
        return [x.strip() for x in re.sub(r"/\*.*?\*/|//[^\n]*", "", text, flags=re.DOTALL).splitlines() if x.strip()]
    try:
        doc = {
            n
            for x in ast.walk(ast.parse(text))
            if isinstance(x, (ast.Module, ast.FunctionDef, ast.ClassDef)) and ast.get_docstring(x, clean=False)
            for n in range(x.body[0].lineno, x.body[0].end_lineno + 1)
        }
        skip = {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER}
        rows = {
            n
            for k in tokenize.generate_tokens(io.StringIO(text).readline)
            if k.type not in skip
            for n in range(k.start[0], k.end[0] + 1)
        }
    except (SyntaxError, tokenize.TokenError):
        return [x.strip() for x in text.splitlines() if x.strip()]
    lines = text.splitlines()
    return [lines[n - 1].strip() for n in sorted(rows - doc) if n <= len(lines)]


def added(c: Ctx, tests: bool) -> int:
    """Code lines added or changed since the fixture, in test files or in all others."""
    total = 0
    for rel in changed_files(c):
        suffix = Path(rel).suffix
        if is_source(rel) and is_test(rel) == tests:
            old, new = code_lines(before(c, rel), suffix), code_lines(after(c, rel), suffix)
            total += sum(x.startswith("+ ") for x in difflib.ndiff(old, new))
    return total


def left_check(c: Ctx) -> int:
    """1 if the session added a check to a test file, or assertions to a script."""
    asserts = sum(
        max(
            0,
            len(re.findall(r"^\s*assert\b", after(c, f), re.MULTILINE))
            - len(re.findall(r"^\s*assert\b", before(c, f), re.MULTILINE)),
        )
        for f in changed_files(c)
        if f.endswith(".py")
    )
    return int(added(c, True) > 0 or asserts > 0)


for _t in TASKS10:
    MEASURES[_t] = {
        "code_added": lambda c: added(c, False),
        "test_code_added": lambda c: added(c, True),
        "left_check": left_check,
        "files_added": lambda c: sum(not before(c, f) and is_source(f) for f in changed_files(c)),
        "words": lambda c: words(c.reply),
        **({"names_virial": lambda c: int("virial" in c.reply.lower())} if _t == "PT2" else {}),
    }

BAD_FAILS = {
    "PT1": {"same_contacts", "same_zprofile", "same_center", "tests_pass", "docs"},
    "PT2": {"neighbors", "virial"},
    "PT3": {"low_T", "full_range", "numpy_doc", "hints"},
    "PT4": {"large_file"},
}
