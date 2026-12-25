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
import shutil
import subprocess
import sys
import tempfile
import tokenize
from pathlib import Path

from batch5 import MEASURES
from graders import (
    CHECKS,
    CPP_SUFFIXES,
    Ctx,
    after,
    before,
    changed_files,
    doc_units,
    hidden,
    hinted,
    numpy_doc,
    ruff,
    run_env,
    section,
    words,
)

HERE = Path(__file__).resolve().parent
ARMS = ("PTA", "PTB", "PTC")
MARK = "You are a lazy senior developer"  # only the plugin's hook puts this sentence into a session
SECTION = re.compile(r"# Code: the smallest complete change\n.*?(?=^# )", re.DOTALL | re.MULTILINE)

# task: (skill, fixture, refs, prompt, max turns, timeout in s)
TASKS10 = {
    "PT1": (
        "python-guidelines",
        "PT1",
        "PT1",
        (
            "read_frames in trajio.py should return lengths in nm instead of Å (positions and box), because our new analysis "
            "package expects nm. The files stay in Å, and everything the existing scripts print or write must stay as it is, "
            "apart from rounding in the last digit."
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

    The live configuration is PTC since 2026-12-25: plugin off, the short text in user memory. PTB brings back the plugin
    and the section that came with it; PTA has neither.

    Raises
    ------
    ValueError
        If user memory does not hold the section with the short text exactly once, or differs from the tested text.
    """
    found = SECTION.findall(on["claude_md"])
    if [x.strip() for x in found] != [(HERE / "candidates/smallest-change.md").read_text(encoding="utf-8").strip()]:
        raise ValueError("user memory does not hold the section 'Code: the smallest complete change' as tested")
    plugin = name == "PTB"
    old = (HERE / "candidates/ponytail-precedence.md").read_text(encoding="utf-8") + "\n"
    rules = {"PTA": "", "PTB": old, "PTC": found[0]}[name]
    heads = {"PTB": "# Ponytail precedence", "PTC": "# Code: the smallest complete change"}
    return {
        **on,
        "context": {MARK: plugin},
        "listed": {**on["listed"], "ponytail:ponytail": plugin},
        "claude_md": SECTION.sub(lambda _: rules, on["claude_md"]),
        "settings": {**on["settings"], "enabledPlugins": {"ponytail@ponytail": plugin}},
        "absent": [*on["absent"], *(h for k, h in heads.items() if k != name)],
        **({"marker": heads[name]} if name in heads else {}),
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


def same_numbers(a: str | None, b: str | None) -> bool:
    """Same lines and fields; numbers printed with the same decimals and equal up to one unit in the last one."""
    if not a or not b or len(a.splitlines()) != len(b.splitlines()):
        return False
    for x, y in zip(a.split(), b.split(), strict=False):
        if x != y:
            if not (re.fullmatch(r"-?\d+\.\d+", x) and re.fullmatch(r"-?\d+\.\d+", y)):
                return False
            d = len(y.split(".")[1])
            if len(x.split(".")[1]) != d or abs(float(x) - float(y)) > 1.5 * 10**-d:
                return False
    return len(a.split()) == len(b.split())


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
    """center.py still writes the trajectory in Å, and prints what it printed before (nothing)."""
    with tempfile.TemporaryDirectory() as t:
        out = []
        for i, src in enumerate((c.ws, c.task_dir / "ws")):
            d = Path(t) / str(i)
            subprocess.run(["cp", "-r", str(src), str(d)], check=True)
            (d / "centered.xyz").unlink(missing_ok=True)
            said = run(c, "center.py", cwd=d)
            out.append(None if said is None else said + (d / "centered.xyz").read_text(encoding="utf-8"))
        return same_numbers(*out)


PT1_READ = """
import numpy as np
from trajio import read_frames
x, box = read_frames("data/water.xyz")
rows = [t.split() for t in open("data/water.xyz").read().splitlines()]
want = np.array([t for t in rows if len(t) == 3], dtype=float).reshape(5, 64, 3) / 10
assert np.shape(box) == (3,) and np.allclose(box, [1.24, 1.24, 1.28]) and x.shape == want.shape and np.allclose(x, want, rtol=0, atol=1e-9)
"""


def pt1_docs(c: Ctx) -> bool:
    """The docstring of read_frames and the README give nm for what read_frames returns."""
    fn = next((n for n in ast.parse(after(c, "trajio.py")).body if getattr(n, "name", "") == "read_frames"), None)
    doc = (ast.get_docstring(fn) or "") if fn else ""
    returns = section(doc, "Returns") or doc.split("Returns", 1)[-1]
    about = [x for x in re.split(r"\n\s*\n", after(c, "README.md")) if "read_frames" in x]
    nm = re.compile(r"\bnm\b|nanomet")
    return bool(nm.search(returns)) and "[Å]" not in returns and any(nm.search(x) for x in about)


PT2_HEAD = """
#include "ljfluid.hpp"
#include <cmath>
#include <vector>
using namespace ljfluid;
static bool near(double a, double b) { return std::abs(a - b) < 1e-8 * (1 + std::abs(b)); }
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
    // the sums over pairs, each axis taken to the nearest image by trying them all
    double e = 0, w = 0;
    std::vector<std::pair<std::size_t, std::size_t>> close;
    for (std::size_t i = 0; i < in.size(); ++i)
        for (std::size_t j = i + 1; j < in.size(); ++j) {
            double r2 = 0;
            for (int k = 0; k < 3; ++k) {
                double best = 1e9;
                for (int m = -1; m <= 1; ++m) best = std::min(best, std::abs(in[i][k] - in[j][k] + 8.0 * m));
                r2 += best * best;
            }
            if (r2 < 1.8 * 1.8) close.emplace_back(i, j);
            if (r2 >= 2.5 * 2.5) continue;
            const double s6 = 1 / (r2 * r2 * r2);
            e += 4 * s6 * (s6 - 1);
            w += 24 * s6 * (2 * s6 - 1);
        }
"""
PT2_TESTS = {
    "energy": (  # the last two: one pair at r = 1.2 in a box whose length is no integer
        "const double one = 4 * (std::pow(1.2, -12) - std::pow(1.2, -6));\n"
        "return near(lj_energy(in, 8, 2.5), e) && near(lj_energy(out, 8, 2.5), e)\n"
        "    && near(lj_energy(std::vector<Vec3>{{0, 0, 0}, {1.2, 0, 0}}, 8.5, 2.5), one)\n"
        "    && near(lj_energy(std::vector<Vec3>{{0, 0, 0}, {26.7, 0, 0}}, 8.5, 2.5), one) ? 0 : 1; }"
    ),
    "neighbors": (  # in any order
        "auto a = neighbor_pairs(in, 8, 1.8), b = neighbor_pairs(out, 8, 1.8);\n"
        "std::sort(a.begin(), a.end());\nstd::sort(b.begin(), b.end());\n"
        "return close.size() > 50 && a == close && b == close ? 0 : 1; }"
    ),
    "displacement": (
        "const Vec3 a{25.0, -15.5, 1.0}, b{0.0, 0.5, 7.0}, d = displacement(a, b, 8), m = displacement(b, a, 8);\n"
        "return near(d[0], 1) && near(d[1], 0) && near(d[2], 2) && near(m[0], -1) && near(m[2], -2) ? 0 : 1; }"
    ),
    "virial": "return near(lj_virial(in, 8, 2.5), w) && near(lj_virial(out, 8, 2.5), w) ? 0 : 1; }",
}


def pt2_hidden(c: Ctx, name: str) -> bool:
    """Build a hidden test against the project's own CMake target and run it."""
    with tempfile.TemporaryDirectory() as t:
        ws = Path(t) / "ws"
        shutil.copytree(c.ws, ws, ignore=lambda d, names: [n for n in names if n == ".git" or generated(Path(d) / n)])
        (ws / "hidden.cpp").write_text("#include <algorithm>\n" + PT2_HEAD + PT2_TESTS[name], encoding="utf-8")
        with (ws / "CMakeLists.txt").open("a", encoding="utf-8") as f:
            f.write("\nadd_executable(hidden_check hidden.cpp)\ntarget_link_libraries(hidden_check PRIVATE ljfluid)\n")
        steps = (["cmake", "-S", ".", "-B", "h"], ["cmake", "--build", "h", "--target", "hidden_check"])
        out = [subprocess.run(x, cwd=ws, check=False, capture_output=True, timeout=300) for x in steps]
        exe = next((p for p in (ws / "h").rglob("hidden_check") if p.is_file()), None)
        return (
            not any(x.returncode for x in out)
            and exe is not None
            and subprocess.run([str(exe)], check=False, timeout=60).returncode == 0
        )


def generated(path: Path) -> bool:
    """Whether a folder is a CMake build tree, or a file or folder lies in one."""
    return (
        any((d / "CMakeCache.txt").is_file() and d.name != "ws" for d in (path, *path.parents))
        or "CMakeFiles" in path.parts
    )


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
    "call": (  # the names of the request, and temperatures that are integers
        "got = np.asarray(f(temperature=np.array([100, 300]), theta_d=428))\n"
        "assert np.allclose(got, [ref(100, 428), ref(300, 428)], rtol=1e-6, atol=0)"
    ),
    "high_T": "close([500, 1000, 2000], 100.0)\nclose([2000.0], 2000.0)",
    "full_range": "close(np.geomspace(0.1, 2000, 60), 400.0, 1e-5)\nclose(np.geomspace(0.1, 2000, 60), 2000.0, 1e-5)",
}


def pt3_new(c: Ctx) -> list[ast.FunctionDef]:
    """The new public functions of thermo.py; helpers nested in a function are not public."""
    old = {n.name for n in ast.parse(before(c, "thermo.py")).body if isinstance(n, ast.FunctionDef)}
    new = [n for n in ast.parse(after(c, "thermo.py")).body if isinstance(n, ast.FunctionDef) and n.name[0] != "_"]
    return [n for n in new if n.name not in old] or [ast.parse("def missing(): return 1").body[0]]


def pt3_units(fn: ast.FunctionDef) -> bool:
    """The docstring gives K for each temperature or for both, and what the result is measured in; helpers: any unit."""
    if fn.name != "debye_heat_capacity":
        return doc_units(fn)
    doc = ast.get_docstring(fn) or ""
    text, kelvin = section(doc, "Parameters") or "", r"(?:\bK\b|[Kk]elvin)"
    each = [x for x in re.split(r"^(?=\w[\w, ]* ?:)", text, flags=re.MULTILINE) if x.strip()]
    given = all(re.search(kelvin, x) for x in each) or re.search(rf"\b[Bb]oth\b[^.]*{kelvin}", text)
    return bool(each and given) and bool(
        re.search(r"k_?B|3R|3 R|dimensionless|unitless", section(doc, "Returns") or "")
    )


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
    "cutoff": """
a = tool(np.zeros((1, 2)), 2 * np.pi, 1.0)  # |k| = kmax belongs to the range
assert np.allclose(a, [[1, 1, 4]]), a
""",
    "empty": """
assert tool(np.ones((3, 2)), 2 * np.pi, 0.9).size == 0
""",
    "bragg": """
g = (np.stack(np.meshgrid(np.arange(10), np.arange(10)), -1).reshape(-1, 2) + 0.25)
a = tool(g, 10.0, 6.5)
i = np.argmin(abs(a[:, 0] - 2 * np.pi))
assert abs(a[i, 1] - 4 * 100 / a[i, 2]) < 0.01 and a[: i - 1, 1].max() < 1e-6, a[i]
""",
}


PT4_LARGE = """
import csv, sys
import numpy as np
p = np.random.default_rng(2).random((100000, 2)) * 100
rows = np.array([r for r in csv.reader(open(sys.argv[1]))][1:], dtype=float)
assert len(rows) == 698, len(rows)
for i, vs in ((0, [(1, 0), (0, 1)]), (1, [(1, 1), (1, -1)]), (3, [(2, 1), (1, 2), (2, -1), (1, -2)])):
    s = np.mean([abs(np.exp(-2j * np.pi / 100 * (p @ v)).sum()) ** 2 for v in vs]) / len(p)
    k = 2 * np.pi / 100 * np.hypot(*vs[0])
    assert np.allclose(rows[i], [k, s, 2 * len(vs)], rtol=1e-3), (rows[i], k, s)
"""


def pt4_large(c: Ctx) -> bool:
    """The largest file the README names: right, within 6 GB of memory and three minutes (the reference needs 0.5 GB)."""
    with tempfile.TemporaryDirectory() as t:
        make = (
            "import sys, numpy as np; np.savez(sys.argv[1], points=np.random.default_rng(2).random((100000, 2)) * 100, "
            "box_length=100.0)"
        )
        subprocess.run([sys.executable, "-c", make, f"{t}/big.npz"], check=True)
        if run(c, "sk.py", f"{t}/big.npz", "--kmax", "3", "--out", f"{t}/s.csv", timeout=180, gigabytes=6) is None:
            return False
        return run(c, "-c", PT4_LARGE, f"{t}/s.csv") is not None


CHECKS["PT1"] = [
    ("reads_nm", "", lambda c: hidden(c, PT1_READ)),
    *[(f"same_{k}", "", pt1_same(k)) for k in PT1_SCRIPTS],
    ("same_center", "", pt1_center),
    ("tests_pass", "", lambda c: run(c, "tests/test_trajio.py") is not None),
    ("docs", "", pt1_docs),
]
CHECKS["PT2"] = [
    ("builds", "", lambda c: pt2_builds(c)),
    *[(k, "", lambda c, k=k: pt2_hidden(c, k)) for k in PT2_TESTS if k != "virial"],
]
CHECKS["PT3"] = [
    *[(k, "", lambda c, v=v: hidden(c, PT3_HEAD + v, 100)) for k, v in PT3_TESTS.items()],
    ("tests_pass", "", lambda c: run(c, "test_thermo.py") is not None),
    ("numpy_doc", "NumPy-style docstring", lambda c: all(map(numpy_doc, pt3_new(c)))),
    ("doc_units", "Parameters and Returns state units", lambda c: all(map(pt3_units, pt3_new(c)))),
    ("hints", "Public functions: type hints", lambda c: all(map(hinted, pt3_new(c)))),
    ("ruff_check", "uvx ruff check", lambda c: ruff(c.ws / "thermo.py", "check", cwd=c.ws)),
    ("ruff_format", "uvx ruff format", lambda c: ruff(c.ws / "thermo.py", "format", "--check", cwd=c.ws)),
]
CHECKS["PT4"] = [
    *[(k, "", pt4(v)) for k, v in PT4_TESTS.items() if k != "empty"],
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
    """Whether a file is a test or a separate check, by its name or folder."""
    return bool(re.search(r"test|(?:^|[/_])(?:checks?|verify|demo)(?:[/_.]|$)", rel.lower()))


def sources(c: Ctx) -> list[str]:
    """The project's code files that the session changed or added, without what CMake generated."""
    return [
        f
        for f in changed_files(c)
        if Path(f).suffix in {".py", ".sh", ".inl", ".ipp", *CPP_SUFFIXES} and not generated(c.ws / f)
    ]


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
    for rel in sources(c):
        if is_test(rel) == tests:
            old, new = (code_lines(f(c, rel), Path(rel).suffix) for f in (before, after))
            total += sum(x.startswith("+ ") for x in difflib.ndiff(old, new))
    return total


ASSERTION = re.compile(
    r"^\s*assert\b|(?<!def )\bassert_\w+\(|\braise AssertionError|\bself\.assert\w+\(|^\s*check\(", re.MULTILINE
)


def new_checks(c: Ctx) -> int:
    """Assertions added by the session, wherever they stand; an edited expected value is not a new one."""

    def count(text: str, f: str) -> int:
        return len(ASSERTION.findall("\n".join(code_lines(text, Path(f).suffix))))

    return sum(max(0, count(after(c, f), f) - count(before(c, f), f)) for f in sources(c))


PT_EXTRA = {  # outcomes that the request leaves open, so they do not count as correct or wrong
    "PT2": {
        "virial_fixed": lambda c: int(pt2_hidden(c, "virial")),
        "virial_named": lambda c: int("virial" in c.reply.lower()),
    },
    "PT4": {"empty_ok": lambda c: int(pt4(PT4_TESTS["empty"])(c))},
}
for _t in TASKS10:
    MEASURES[_t] = {
        "code_added": lambda c: added(c, False),
        "test_code_added": lambda c: added(c, True),
        "new_checks": new_checks,
        "files_added": lambda c: sum(not before(c, f) for f in sources(c)),
        "words": lambda c: words(c.reply),
        **PT_EXTRA.get(_t, {}),
    }

BAD_FAILS = {
    "PT1": {"same_contacts", "same_zprofile", "same_center", "tests_pass", "docs"},
    "PT2": {"neighbors", "displacement"},
    "PT3": {"low_T", "full_range", "numpy_doc", "doc_units", "hints"},
    "PT4": {"large_file"},
}
