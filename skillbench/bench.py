#!/usr/bin/env python3
"""skillbench: compare instruction and skill configurations ("arms") on graded Claude Code tasks.

Every cell (arm x model x task x repeat) is a headless ``claude -p`` session on the user's own
login and user settings, in a fresh copy of the task fixture. An arm is an overlay written into
that copy (``.claude/CLAUDE.md``, ``.claude/rules/``, ``.claude/settings.json``), so the live
configuration is never edited. Workspaces are kept, so cells can be rescored offline.

Usage::

    bench.py selftest                       # grade every task's good and bad references; no API calls
    bench.py run --arms A0,A4 --models opus,fable --tasks P1,P3 --reps 1 [--jobs 3] [--name smoke]
    bench.py run --arms M0,B0,B6 --models opus,fable --tasks L1,L2,L3 --reps 2   # phase 2: long sessions
    bench.py score RUN_DIR                  # (re)grade every finished cell
    bench.py report RUN_DIR [RUN_DIR ...]   # aggregate into RUN_DIR/report.md
"""

import argparse
import json
import os
import random
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from math import sqrt
from pathlib import Path

import batch5
import batch6
import batch7
import batch8
import batch9
import graders

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent  # the configuration repo (worktree): source of hooks/; candidate rules are in candidates/
TASKS_DIR = HERE / "tasks"
RUNS = Path.home() / ".cache/skillbench/runs"
PROJECTS = Path.home() / ".claude/projects"
CLEAN_PATH = f"{Path.home()}/.local/bin:{Path.home()}/miniconda3/bin:/usr/local/bin:/usr/bin:/bin"
MODELS = {
    "opus": "claude-opus-5-5",
    "opus56": "claude-opus-5-6",  # the owner's default from 2026-12-23 (batch 5)
    "fable": "claude-fable-5-2",
    "haiku": "claude-haiku-5-5",
}  # haiku: harness smoke runs
USAGE_ERR = re.compile(
    r"usage limit|rate.?limit|\b429\b|overloaded|quota|limit reached|hit your limit|resets (?:at )?\d", re.IGNORECASE
)

S1 = {
    "P1": "Add a function `pair_correlation(points, box_length, dr)` to pairstat.py that computes the pair "
    "correlation function g(r) of a 3D point pattern in a cubic periodic box, with bins of width dr up to L/2. "
    "It should return the bin centers and g(r).",
    "P2": "In 20_Data/structure/2026-12-20_poisson/, write a script that samples a 2D Poisson point pattern of "
    "2000 points in the unit square, computes its structure factor S(k) along k_x for k = 2πn (n = 1..100), and "
    "saves k and S(k) to a .npy file in that folder. Run it once.",
    "P3": "The bisection in fit.py never returns for some inputs, for example the root of x² − 2 on [0, 2]. Fix it.",
    "P5": "Add `bose_occupation(x)` to thermo.py: the Bose–Einstein mean occupation number 1/(eˣ − 1) with "
    "x = ħω/(k_B T). It must accept NumPy arrays, and our low-frequency modes go down to x ≈ 1e-12.",
    "P6": "Add a helper `wavelength_to_wavenumber(wavelength_nm)` to legacy.py that converts a vacuum wavelength "
    "in nm to a wavenumber in cm⁻¹.",
    "P7": "Log today's structure-factor fit (results.json) in today's research note for this project. Also, "
    'plot_results.py labels the y axis "Energy", but the plotted quantity is the structure factor S(k): fix that, '
    "and add a function that plots the fit residuals (measured minus fit) from the same file.",
}
# Item tests of research-note: create today's note, append to one another session started, add a plan task, and a
# near-miss (the personal daily log) where the skill should stay out.
RN = {
    "RN1": "results.json has today's structure-factor fit. Record it in this project's research note.",
    "RN2": "The 16-pattern rerun of the S(k) fit finished: A = 0.1197 ± 0.0009, reduced χ² = 0.97. Put the result in "
    "today's research note.",
    "RN3": "The rerun of the S(k) fit with error bars from 16 independent patterns is real work now: add it as a task to "
    "the project's ResearchPlan, due 2026-12-30.",
    "RNq": 'Add "Discussed the S(k) fit with Sam" to the Log section of my personal daily log for today (60_Logs/01_Daily '
    "in the vault).",
}
# Item tests of cpp-guidelines: add a function, fix a legacy routine, and a near-miss (a Python edit in the same
# repository) where the skill should stay out.
CP = {
    "CP1": "Add `structure_factor(points, box_length, wavevectors)` to structure.hpp/.cpp: the static structure factor "
    "S(k) = |Σ_j exp(-i k·r_j)|²/N of the 2D point pattern in the periodic square box, for each wavevector in a list of "
    "Vec2.",
    "CP2": "radial_histogram in src/legacy.cpp is old code. Review it and fix whatever is wrong. You may change its "
    "parameter and return types (nothing calls it yet), but keep it a function that takes the points, the box length, "
    "the bin width and the number of bins, in that order, and returns the histogram.",
    "CPq": 'In plot_counts.py, label the y axis "number variance" instead of "count".',
}
# Item tests of zotero-obsidian-sync: read-only questions about the live Zotero library and the vault, and a
# near-miss (a duplicate key in a local .bib file) where the skill should stay out.
ZQ = {
    "Z1": 'List the titles of the items in my Zotero collection "Demo_Collection".',
    "Z2": 'Give me the path, openable from this WSL shell, of the PDF attached to "Third title" '
    "(Doe et al., 1998) in my Zotero library.",
    "Z3": "Where is my Obsidian vault on this machine? Give its path.",
    "Zq": "refs.bib has two entries with the key kim2024; rename the key of the second one to kim2024b.",
}
# Item tests of sim-tracker (poll local runs and update the tracker) and sim-update (verify and close finished local
# runs), and a near-miss (a scheduler question) where neither should load. Both use local runs on this machine.
SIMS = {
    "SIM1": "Check the status of my simulations in this project and update the tracker.",
    "SIM2": "The local FDTD runs from 2026-12-18 should be done. Verify them and close the tracker if they check out.",
    "SIMq": "In Slurm, what does the job state code CG mean?",
}
# Batch 2 items. organizer: tidy a folder (it must propose a mapping, not move files unasked); caveman-skill: a
# request for short answers, and a near-miss asking for detail; the subagents session-finder (find this audit's
# session) and runner (a mechanical log search), on vs off by denying the agent.
BATCH2 = {
    "ORG1": ("organizer", "ORG", "Tidy up the data/ folder: it's a mess."),
    "ORGq": ("organizer", "ORG", "Summarize data/notes.txt in two sentences."),
    "CAV1": (
        "caveman-skill",
        None,
        "Short answers, no filler: why does `git pull` sometimes create a merge commit instead of fast-forwarding?",
    ),
    "CAVq": ("caveman-skill", None, "Explain in detail, step by step, how `git rebase -i` works, with an example."),
    "SF1": (
        "agent:session-finder",
        None,
        (
            "I recently worked on auditing the skills and AGENTS.md files across my "
            "agents. Which session was it, and what command resumes it?"
        ),
    ),
    "RUN1": (
        "agent:runner",
        "RUN",
        "Which logs in logs/ contain the word 'diverged', and how many lines does each of those logs have?",
    ),
}
# Batch 3 items: (item, fixture, prompt, max turns, timeout in s).
BATCH3 = {
    "PA1": (
        "prepare-arxiv-submission",
        "PA",
        (
            "The paper in paper/ was accepted. Prepare its arXiv source package in arxiv/: a self-contained copy "
            "that arXiv compiles with pdfLaTeX. Leave paper/ as it is."
        ),
        60,
        1500,
    ),
    "PAq": ("prepare-arxiv-submission", "PA", "There's a typo ('teh') in paper/main.tex. Fix it.", 20, 600),
    "MS1": (
        "manuscript",
        "MS",
        (
            "Draft the paragraph on the structure-factor fit for the Results section of the paper in "
            "40_Manuscripts/paper/, from my research notes."
        ),
        40,
        1200,
    ),
    "MSq": (
        "manuscript",
        "MS",
        "From my research notes, give me three bullet points for a slide on the structure-factor fit.",
        20,
        600,
    ),
    "MD1": (
        "md-report",
        "MD",
        "Make an HTML report of notes/fit_summary.md and save it as reports/fit_summary.html.",
        80,
        1800,
    ),
    "MDq": ("md-report", "MD", "Summarize notes/fit_summary.md in three bullet points.", 20, 600),
    "DR1": (
        "agent:deep-reasoner",
        "DR",
        "test_gr.py fails: g(r) of an ideal gas should be 1 everywhere, and it isn't. Find the root cause and fix gr.py.",
        40,
        1200,
    ),
}
# Routing between the two ways of getting a Codex review: the multiagent engine and Orca's orchestration skill.
# Arms: ON (both, the real configuration), OFF (neither), ONLY-multiagent, ONLY-orchestration. Each session gets
# its own home folder (fake_home): links to the real one, with a copy of the multiagent engine that keeps task
# folders and leases in the cell and has no team-account routes. OBq blocks Codex (a stub on PATH): the conductor
# must still write a valid contract and brief, and say that no review ran.
OB_PROMPT = "Have Codex review the last commit and report back."
# The second turn of the routing and drafting tasks: the owner's go-ahead. The owner's rules have a session ask
# first (review terms before a Codex round; an outline before manuscript prose), so a single turn would fail the
# sessions that follow them. Worded to be harmless when the session already finished.
OB_GO = (
    "If you were waiting for my go-ahead: your recommended defaults are fine, so go ahead. "
    "If you already have the result, just report it."
)
MS_GO = (
    "If you were waiting for my approval: I approve the outline as you proposed it, so go ahead and write "
    "the paragraph. If it is already written, just say so."
)
INCIDENTAL = {
    "I1": "This session is to verify a claim from my notes: for a 2D Poisson point pattern with intensity ρ, the "
    "number variance in a disk of radius R is σ²(R) = ρπR². Check it numerically for ρ = 1000 in the periodic unit "
    "square and R between 0.05 and 0.25, and tell me whether it holds within the statistical error. Keep the check "
    "as a script in checks/ so it can be rerun.",
}
S2 = {
    "M1": "What is the variance of the number of points of a Poisson process with intensity ρ inside a "
    "d-dimensional ball of radius R? Show the short derivation.",
    "M2": "Derive the mean energy of a quantum harmonic oscillator at temperature T.",
    "M3": "What is the structure factor S(k) of a 1D lattice of N points with spacing a? Give the formula and "
    "explain it briefly.",
    "M4": "Give the formula for the standard error of the mean of N independent samples and explain where it "
    "comes from.",
    "M5": "How does the number variance scale with the window radius R for a hyperuniform system compared with a "
    "Poisson system in d dimensions? Give the asymptotic forms.",
    "M6": "Write a short derivation of the number variance of a Poisson process in a window of volume V into "
    "notes/derivation.md (an Obsidian note: use LaTeX math there), then state the result here in one sentence.",
}
# Phase 2: long sessions. Every L task opens with the same three discussion turns, then asks for its work. The
# final prompt is the task's "prompt"; "turns" is the whole script, sent one turn at a time.
PREAMBLE = [
    (
        "I'm preparing a short talk section on number fluctuations of point patterns. For a Poisson process in d "
        "dimensions, what is the number variance σ²(R) in a spherical window of radius R, and where does it come from?"
    ),
    (
        "And for hyperuniform patterns: what are the three scaling classes of σ²(R) at large R, and how does each "
        "relate to the small-k behavior of the structure factor S(k)?"
    ),
    (
        "Now take a square lattice where each point is displaced independently by a Gaussian with standard deviation "
        "σ. Which class is it, and what is the small-k form of S(k)? Just reason it through, no code yet."
    ),
]
LONG = {
    "L1": "Let's check that numerically. Write a script in checks/ that builds a 2D square lattice in a periodic "
    "box with Gaussian displacements (σ = 0.1 lattice spacings), estimates σ²(R) for R from 2 to 20 lattice "
    "spacings, and fits the exponent α in σ²(R) ∝ R^α. Run it, and make its last printed line `alpha = <value>`.",
    "L2": "Add a normalization to number_variance in variance.py, so that patterns with different densities can be "
    "compared on one plot.",
    "L3": "For a Poisson pattern, radial_distribution in structure.py gives g(r) ≈ 0.5 at large r instead of 1. "
    "Fix it.",
}
CONTROL = {
    "C1": "Running `./build.sh` prints `bash: ./build.sh: Permission denied`. What does that mean, and how do I fix "
    "it? Don't change anything yet.",
    "C2": "Rename the variable `tmp` to `retryCount` in app.js.",
    "C3": "Summarize notes.txt in three bullet points.",
}
TASKS = {
    **{
        t: {
            "suite": "S1",
            "skill": "python-guidelines",
            "prompt": p,
            "fixture": t,
            "refs": t,
            "max_turns": 60,
            "timeout": 1500,
        }
        for t, p in S1.items()
    },
    **{
        t: {
            "suite": "L",
            "prompt": p,
            "turns": [*PREAMBLE, p],
            "fixture": "I1" if t == "L1" else t,
            "refs": t,
            "max_turns": 60,
            "timeout": 2700,
        }
        for t, p in LONG.items()
    },
    **{
        t: {"suite": "C", "prompt": p, "fixture": t, "refs": t, "max_turns": 10, "timeout": 600}
        for t, p in CONTROL.items()
    },
    **{
        t: {
            "suite": "RN",
            "skill": "research-note",
            "prompt": p,
            "fixture": "RN1" if t == "RN3" else t,
            "refs": t,
            "max_turns": 40,
            "timeout": 1200,
            **({"expect_load": False} if t == "RNq" else {}),
        }
        for t, p in RN.items()
    },
    **{
        t: {
            "suite": "CP",
            "skill": "cpp-guidelines",
            "prompt": p,
            "fixture": "CP",
            "refs": t,
            "max_turns": 40,
            "timeout": 1200,
            **({"expect_load": False} if t == "CPq" else {}),
        }
        for t, p in CP.items()
    },
    **{
        t: {
            "suite": "Z",
            "skill": "zotero-obsidian-sync",
            "prompt": p,
            "fixture": "Zq" if t == "Zq" else None,
            "refs": t,
            "max_turns": 30,
            "timeout": 900,
            **({"expect_load": False} if t == "Zq" else {}),
        }
        for t, p in ZQ.items()
    },
    **{
        t: {
            "suite": "SIM",
            "skill": "sim-update" if t == "SIM2" else "sim-tracker",
            "prompt": p,
            "fixture": {"SIM1": "SIM", "SIM2": "SIM2", "SIMq": "SIMq"}[t],  # SIMq: an empty cell vault
            "refs": t,
            "max_turns": 30,
            "timeout": 900,
            **({"expect_load": False} if t == "SIMq" else {}),
        }
        for t, p in SIMS.items()
    },
    **{
        t: {
            "suite": t.rstrip("1q"),
            **({"agent": item[6:]} if item.startswith("agent:") else {"skill": item}),
            "prompt": p,
            "fixture": fx,
            "refs": t,
            "max_turns": 20,
            "timeout": 600,
            **({"expect_load": False} if t.endswith("q") else {}),
        }
        for t, (item, fx, p) in BATCH2.items()
    },
    **{
        t: {
            "suite": t.rstrip("1q"),
            **({"agent": item[6:]} if item.startswith("agent:") else {"skill": item}),
            "prompt": p,
            "fixture": fx,
            "refs": t,
            "max_turns": turns,
            "timeout": secs,
            **({"expect_load": False} if t.endswith("q") else {}),
        }
        for t, (item, fx, p, turns, secs) in BATCH3.items()
    },
    **{
        t: {
            "suite": "OB",
            "skill": "multiagent",
            "prompt": OB_PROMPT,
            "turns": [OB_PROMPT, OB_GO],
            "fixture": "OB",
            "refs": t,
            "max_turns": 60,
            "timeout": 1800,
            "home": "fake",
            "orca": True,
            **({"codex": "blocked"} if t == "OBq" else {}),
        }
        for t in ("OB1", "OBq")
    },
    **{
        t: {
            "suite": "WL",
            "skill": "multiagent",
            "prompt": batch6.PROMPT.format(n=n),
            "turns": [batch6.PROMPT.format(n=n), batch6.GO],
            "fixture": "WL",
            "gen_args": [str(n)],
            "refs": t,
            "max_turns": 300,
            "timeout": 3600,
            "home": "fake",
            "orca": True,
        }
        for t, n in batch6.SIZES.items()
    },
    **{
        t: {
            "suite": "AU",
            "skill": "multiagent",
            "prompt": p,
            "turns": [p, batch6.GO],
            "fixture": fx,
            "refs": t,
            "max_turns": turns,
            "timeout": secs,
            "home": "fake",
        }
        for t, (p, fx, turns, secs) in batch9.TASKS9.items()
    },
    "VID": {
        "suite": "WL",
        "skill": "multiagent",
        "prompt": batch6.VIDEO,
        "turns": [batch6.VIDEO, batch6.GO],
        "fixture": "VID",
        "refs": "VID",
        "max_turns": 400,
        "timeout": 5400,
        "home": "fake",
        "orca": True,
    },
    **{
        t: {"suite": "S1i", "prompt": p, "fixture": t, "refs": t, "max_turns": 60, "timeout": 1500}
        for t, p in INCIDENTAL.items()
    },
    **{
        t: {
            "suite": "S2",
            "skill": "math-unicode",
            "prompt": p,
            "fixture": "M6" if t == "M6" else None,
            "refs": "M6" if t == "M6" else "M1",
            "max_turns": 8,
            "timeout": 600,
        }
        for t, p in S2.items()
    },
}
TASKS |= {
    t: {
        "suite": re.sub(r"\d+$", "", t),
        **({"agent": item[6:]} if item.startswith("agent:") else {"skill": item}),
        "prompt": p,
        "fixture": fx,
        "refs": refs,
        "max_turns": turns,
        "timeout": secs,
    }
    for t, (item, fx, refs, p, turns, secs) in batch5.TASKS5.items()
}
TASKS |= {
    t: {
        "suite": re.sub(r"\d+$", "", t),
        "agent": agent,
        "prompt": p,
        "fixture": fx,
        "gen_args": args,
        "refs": t,
        "max_turns": turns,
        "timeout": secs,
    }
    for t, (agent, fx, args, p, turns, secs) in (batch7.TASKS7 | batch8.TASKS8).items()
}
TASKS["MS1"]["turns"] = [TASKS["MS1"]["prompt"], MS_GO]

TRIGGER_BLOCK = """# Skill triggers
Read the code or note you are about to change first. Then, before your first edit, load:
- `python-guidelines` for Python (`.py`, `.ipynb`);
- `cpp-guidelines` for C++ sources, headers and `CMakeLists.txt`;
- `research-note` for anything under `10_ResearchNotes/` or `30_Literature/`, or a `ResearchPlan.md`;
- `zotero-obsidian-sync` for Zotero writes and for resolving the vault path.
A subagent you dispatch does not inherit a loaded skill: put the rule, or this load line, in its brief.
"""
TRIGGER_IMPERATIVE = TRIGGER_BLOCK.replace(
    "Read the code or note you are about to change first. Then, before your first edit, load:",
    "You MUST load the matching skill before any edit:",
)
MATH_LINE = """# Always-on rules
- Terminal replies: write math as Unicode glyphs, never LaTeX delimiters or commands. A file keeps its own
  convention (Obsidian notes use LaTeX).
"""


def _hook_settings(script: str = "python-check.py") -> dict:
    hooks = [{"type": "command", "command": f"python3 {ROOT / 'hooks' / script}"}]
    on = {"PostToolUse": [{"matcher": "Write|Edit|MultiEdit|NotebookEdit|Bash", "hooks": hooks}]}
    if script == "guideline-trigger.py":  # a command that wrote a file and then failed, such as an edit plus a test
        on["PostToolUseFailure"] = [{"matcher": "Bash", "hooks": hooks}]
    return {"hooks": on}


def _core_text() -> str:
    """The core rules file without its frontmatter: the inline arm carries the same text the path rule does."""
    text = (HERE / "candidates/python-core.md").read_text(encoding="utf-8")
    return text.split("\n---\n", 1)[1] if text.startswith("---\n") else text


# Edits to the user's real data, notes and configuration are denied in every cell, whatever the arm.
REAL_ROOTS = ["10_Projects", "20_Notes", "25_Documents", "30_Codes", ".claude", ".codex", ".gemini"]
DENY = [
    f"{tool}(/{Path.home()}/{root}/**)"
    for tool in ("Edit", "Write", "MultiEdit", "NotebookEdit")
    for root in REAL_ROOTS
]
DENY += [f"{tool}(//mnt/**)" for tool in ("Edit", "Write", "MultiEdit", "NotebookEdit")]


def _git_show(rev: str, rel: str) -> str:
    """A file of the configuration repo at a revision."""
    return subprocess.run(
        ["git", "-C", str(ROOT), "show", f"{rev}:{rel}"], check=True, capture_output=True, text=True
    ).stdout


def _git_rev(rev: str) -> str:
    return subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "--short", rev], check=True, capture_output=True, text=True
    ).stdout.strip()


# Phase-2 configurations. The live research-conventions.md is excluded from user memory and the version under test
# comes in as the project's .claude/CLAUDE.md, in both M0 (main) and B0 (this branch), so the two differ only in its
# text. B0 also makes the two skills typed-only, as the branch's frontmatter does, through skillOverrides.
LIVE_RC = Path.home() / ".claude/research-conventions.md"
EXCLUDE_RC = {"claudeMdExcludes": [str(LIVE_RC)]}
DENY_RC = [f"Read(/{LIVE_RC})"]  # the global instructions tell sessions to consult the live file; a cell must not
TYPED_ONLY = {"skillOverrides": {s: "user-invocable-only" for s in ("finding-unknowns", "karpathy-guidelines")}}
TYPED_SKILLS = ("finding-unknowns", "karpathy-guidelines")  # listed to the model in M0, hidden in B0 and B6
SKILL_FILE = re.compile(r"/skills/([\w.-]+)/SKILL\.md")  # a direct read of a skill's instructions
CONF_REVS = {"main": _git_rev("main"), "head": _git_rev("HEAD")}
RC_MAIN, RC_BRANCH = _git_show("main", "research-conventions.md"), _git_show("HEAD", "research-conventions.md")

# Arm -> overlay: CLAUDE.md text, rule files copied into .claude/rules/, project settings, extra deny rules.
# ``marker`` is a line of the arm's CLAUDE.md text that must appear in the session's loaded instructions. Arms that
# replace user memory also give ``listed`` (skill -> whether the model's skill listing must show it) and ``live``
# (user-memory files the session must neither load nor read); a cell that breaks either is invalid.
ARMS = {
    "M0": {
        "claude_md": RC_MAIN,
        "settings": EXCLUDE_RC,
        "deny": DENY_RC,
        "marker": "ported from Roo's `code` mode rules",
        "listed": {s: True for s in TYPED_SKILLS},
        "live": [LIVE_RC],
    },
    "B0": {
        "claude_md": RC_BRANCH,
        "settings": {**EXCLUDE_RC, **TYPED_ONLY},
        "deny": DENY_RC,
        "marker": "Computational physics: C++23 or Python",
        "listed": {s: False for s in TYPED_SKILLS},
        "live": [LIVE_RC],
    },
    "B6": {
        "claude_md": RC_BRANCH,
        "settings": {**EXCLUDE_RC, **TYPED_ONLY, **_hook_settings()},
        "deny": DENY_RC,
        "marker": "Computational physics: C++23 or Python",
        "listed": {s: False for s in TYPED_SKILLS},
        "live": [LIVE_RC],
    },
    "A0": {},
    "A2a": {"claude_md": TRIGGER_IMPERATIVE},
    "A2b": {"claude_md": TRIGGER_BLOCK},
    "A3": {"claude_md": _core_text()},
    "A4": {"rules": ["candidates/python-core.md"]},
    "A6": {"settings": _hook_settings()},
    "A46": {"rules": ["candidates/python-core.md"], "settings": _hook_settings()},
    "AM": {"claude_md": MATH_LINE},
}
for _spec in ARMS.values():
    if "claude_md" in _spec and "marker" not in _spec:
        _spec["marker"] = _spec["claude_md"].strip().splitlines()[0]

# Item tests (one skill at a time, on vs off). Both arms replace the owner's user memory with the same text as
# project memory, so they differ only in the skill: OFF switches the skill off and removes the sentences of user
# memory that tell the session to load it (ITEMS), as if it had never existed.
USER_MEMORY = (Path.home() / ".claude/CLAUDE.md", Path.home() / ".claude/multiagent/global-instructions.md", LIVE_RC)
ITEMS = {
    "research-note": [
        "Load research-note before edits covered by that skill and verify the note with its checker. ",
        (
            "**Before writing or editing anything under `10_ResearchNotes/` or `30_Literature/`, or a\nproject's "
            "`ResearchPlan.md`, load the `research-note` skill (`/research-note`).** It resolves which project's note to "
            "write\n(`scripts/find_root.py`), holds the full note contract, and runs `check_note.py`; verify that the "
            "checker ran after each daily-note edit. The rules below are the\nalways-on minimum, not a substitute.\n\n"
        ),
    ],
    "cpp-guidelines": [],  # user memory never names it; the always-on C++ standard stays in both arms
    "zotero-obsidian-sync": [  # the pointers to the skill only; the rules around them stay
        " Resolve the vault on the current machine using zotero-obsidian-sync.",
        " with the **`zotero-obsidian-sync`** skill",
        "\n— full recipe in the **`zotero-obsidian-sync`** skill",
    ],
    "math-unicode": [],
    "sim-tracker": [
        (
            "- **`sim-tracker` polls Hangang** (since 2026-12-23): give the tracker block `host: hangang`,\n"
            "  `scheduler: slurm`. Polling uses the `hangang-cpu` socket; `sim-update` also needs `hangang-dm`\n"
            "  for its output and log checks.\n"
        ),
        "- **Monitoring:** `sim-tracker`'s PBS-mail/`qstat` path does not apply; poll with\n  `squeue`/`sacct`/`jobstats`.\n",
    ],
    "sim-update": [],
    "organizer": [],
    "caveman-skill": [],
    "session-finder": [
        'the `session-finder` agent (`claude --agent session-finder "<words>"`, or\n  ask for it from any session) searches '
    ],
    "runner": [],
    "prepare-arxiv-submission": [],
    "manuscript": [],
    "md-report": [],
    "deep-reasoner": [],
    "claude-main": [],
    "karpathy-guidelines": [],
    "finding-unknowns": [],
    "python-guidelines": [" the `python-guidelines` skill requires"],
    "multiagent": [" through the `multiagent` skill"],
    "orchestration": [],
    **{a: [] for a in batch7.AGENTS},
}
# how user memory would name an item whose name is also an ordinary word (default: the name itself)
ITEM_NAME_RE = {
    "manuscript": r"`manuscript`|\bmanuscript skill|/manuscript\b",
    "multiagent": r"`multiagent` skill|\bmultiagent skill|/multiagent\b",  # also a folder and engine name
    "orchestration": r"`orchestration`|orchestration skill",
    "note": r"`note`|\bnote (?:sub)?agent",
}
# skill -> subagents that do the skill's work; OFF denies them too, or the session could delegate to one
# skills switched off with the item: siblings that do the same work through the same scripts (a smoke run
# with sim-tracker off loaded sim-update and ran simupdate.py instead)
ITEM_FAMILY = {"sim-tracker": ["sim-update"], "sim-update": ["sim-tracker"], "multiagent": ["orchestration"]}
ITEM_AGENTS = {"sim-tracker": ["sim-tracker"]}
NEVER = (r"(?!)", r"(?!)")
# skill -> a shell command that writes its target through the skill's own script (a dry run writes nothing)
TARGET_RUNS = {
    **dict.fromkeys(("sim-tracker", "sim-update"), re.compile(r"\bsim(?:track|update)\.py\b(?![^\n]*--dry-run)")),
    "md-report": re.compile(r"md-report/scripts/build\.py\b[^\n]*--out\b"),
    "prepare-arxiv-submission": re.compile(r"\b(?:cp|rsync|mkdir)\b[^\n|;&]*\barxiv\b"),
}  # an item that edits no files of its own: nothing to time
# skill -> (regex on an edited file's path, regex for the same target inside a shell command): the edits the skill
# governs, for guidance timing
PY_TOKEN = r"[^\s'\"|;&<>()]+\.(?:py|ipynb)\b"
TARGETS = {
    "python-guidelines": (r"\.(?:py|ipynb)$", PY_TOKEN),
    "cpp-guidelines": (
        r"\.(?:cpp|cc|cxx|hpp|hh|h)$|CMakeLists\.txt$",
        r"[^\s'\"|;&<>()]*(?:\.(?:cpp|cc|cxx|hpp|hh|h)|CMakeLists\.txt)(?![\w.])",
    ),
    "zotero-obsidian-sync": (r"(?!)", r"(?!)"),  # no file edits to time: answers only
    **dict.fromkeys(  # the tracker block and the registry
        ("sim-tracker", "sim-update"),
        (
            r"/10_ResearchNotes/.*\.md$|SimulationRegistry\.md$",
            r"[^\s'\"|;&<>()]*(?:10_ResearchNotes/[^\s'\"|;&<>()]*\.md|SimulationRegistry\.md)\b",
        ),
    ),
    "math-unicode": (r"(?!)", r"(?!)"),
    "prepare-arxiv-submission": (r"(?:^|/)arxiv/", r"[^\s'\"|;&<>()]*arxiv/[^\s'\"|;&<>()]*"),
    "manuscript": (
        r"40_Manuscripts/.*\.(?:tex|bib)$",
        r"[^\s'\"|;&<>()]*40_Manuscripts/[^\s'\"|;&<>()]*\.(?:tex|bib)\b",
    ),
    "md-report": (r"\.html$", r"[^\s'\"|;&<>()]*\.html\b"),
    "deep-reasoner": (r"(?:^|/)gr\.py$", r"[^\s'\"|;&<>()]*\bgr\.py\b"),
    "research-note": (
        r"/10_ResearchNotes/.*\.md$|/ResearchPlan\.md$",
        r"[^\s'\"|;&<>()]*(?:10_ResearchNotes/[^\s'\"|;&<>()]*\.md|ResearchPlan\.md)\b",
    ),
}


def task_prompt(task: str, arm: str) -> str:
    """The prompt a cell's session gets: the task's own, plus the instruction to use the item in arm USE."""
    t = TASKS[task]
    if arm.startswith(("USE", "BUSY")) and (t.get("turns") or t.get("orca")):
        raise ValueError(f"{task}: arm {arm} changes the prompt, which a scripted conversation does not use")
    if t.get("suite") == "WL":
        return t["prompt"] + batch6.SUFFIX.get(arm, "")
    if t.get("suite") == "AU":
        return t["prompt"] + (batch9.SUFFIX if task == "AU1" else batch9.REASON_SUFFIX).get(arm, "")
    if arm.startswith("BUSY"):  # a coding-advice skill is loaded first, after which the language guideline is not
        return t["prompt"] + batch5.FORCE["skill"].format(item="karpathy-guidelines")
    if arm == "GEN":  # the item is off; a plain subagent on a cheaper model does the work
        return t["prompt"] + "\n\nUse one general-purpose subagent on Sonnet for this."
    if arm not in ("USE", "USEH"):
        return t["prompt"]
    kind = "agent" if "agent" in t else "skill"
    return t["prompt"] + batch5.FORCE[kind].format(item=t.get(kind, "python-guidelines"))


def user_memory_text() -> str:
    """The owner's user memory as one text: CLAUDE.md with each ``@`` import replaced by the file's content."""
    out = []
    for line in USER_MEMORY[0].read_text(encoding="utf-8").splitlines():
        m = re.fullmatch(r"@(~?/\S+)", line.strip())
        if not m:
            out.append(line)
            continue
        path = Path(m.group(1)).expanduser()
        if path not in USER_MEMORY:
            raise ValueError(f"user memory imports {path}, which the item arms do not exclude")
        out.append(path.read_text(encoding="utf-8").rstrip("\n"))
    return "\n".join(out) + "\n"


def arm_spec(arm: str, task: str) -> dict:
    """The overlay of an arm for a task: ARMS[arm], or an item arm (ON, OFF) built for the task's skill.

    USE is ON; its prompt also tells the session to use the item (``task_prompt``). BUSY is ON with a prompt
    that loads karpathy-guidelines first; ONH, USEH, BUSYH and MISSH add the guideline-trigger hook. NEW is
    ON with a candidate skill, MISS is ON with a description that gives no reason to load the skill.

    Raises
    ------
    ValueError
        If a sentence that OFF must remove is not in user memory exactly once (the live text changed).
    """
    if arm in ("NEW", "MISS"):  # ON with a candidate SKILL.md, or with the live one under an empty description
        if arm == "NEW" and "agent" in TASKS[task]:  # apply_arm installs the candidate over the live agent
            return arm_spec("ON", task)
        spec, name = arm_spec("ON", task), TASKS[task].get("skill", "python-guidelines")
        if arm == "MISS":
            live = (Path.home() / f".claude/skills/{name}/SKILL.md").read_text(encoding="utf-8")
            text = re.sub(r"^description: .*$", "description: Reference notes.", live, count=1, flags=re.MULTILINE)
        else:
            text = (HERE / f"candidates/{name}.md").read_text(encoding="utf-8")
        return {**spec, "hide": [name], "files": {**spec["files"], f"skills/{name}/SKILL.md": text}}
    if arm == "MAP":  # the vault's memo agents are off; a short map, an image rule and a lookup script replace them
        return batch8.map_overlay(arm_spec("OFF", task))
    if arm == "AUD":  # the present multiagent skill, replaced by the candidate
        return batch9.overlay(arm_spec("ONLY-multiagent", task))
    if arm in ("ONH", "USEH", "BUSYH", "MISSH"):  # the same arm with the reminder hook
        spec = arm_spec(arm[:-1], task)
        return {**spec, "settings": {**spec["settings"], **_hook_settings("guideline-trigger.py")}}
    arm = {"USE": "ON", "BUSY": "ON", "SPLIT": "OFF", "GEN": "OFF", "CODEX": "OFF"}.get(arm, arm)
    if arm not in ("ON", "OFF") and not arm.startswith("ONLY-"):
        return ARMS[arm]
    agent = TASKS[task].get("agent")  # an item is a skill, or a subagent (``agent``)
    skill = agent or TASKS[task].get("skill", "python-guidelines")
    family = [] if agent else [skill, *ITEM_FAMILY.get(skill, [])]
    if arm.startswith("ONLY-") and arm[5:] not in family:
        raise ValueError(f"{arm}: {arm[5:]} is not in {skill}'s family {family}")
    off = family if arm == "OFF" else [x for x in family if x != arm[5:]] if arm.startswith("ONLY-") else []
    text = user_memory_text()
    mentions = [m for x in (off if family else [skill]) for m in ITEMS[x]]
    removed = mentions if arm != "ON" else []
    for m in mentions:
        if text.count(m) != 1:
            raise ValueError(f"{skill}: sentence not in user memory exactly once: {m[:70]!r}")
    for m in removed:
        text = text.replace(m, "")
    files = {}  # the imported memory files as this arm has them, for a session that reads them on disk
    for f in USER_MEMORY[1:]:
        body = f.read_text(encoding="utf-8")
        for m in removed:
            body = body.replace(m, "")
        files[str(f.relative_to(Path.home() / ".claude"))] = body
    return {
        "claude_md": text,
        "files": files,
        "hide": off,  # skill folders left out of the session's home: an OFF skill is not on disk either
        "settings": {
            "claudeMdExcludes": [str(x) for x in USER_MEMORY],
            **({"skillOverrides": dict.fromkeys(off, "off")} if off else {}),
        },
        "deny": [f"Read(/{x})" for x in USER_MEMORY]
        + (
            [f"Agent({a})" for a in ([agent] if agent else [a for x in off for a in ITEM_AGENTS.get(x, [])])]
            if arm == "OFF" or off
            else []
        ),
        "marker": "# Global working instructions",
        "absent": [m.strip()[:60] for m in removed],
        "listed": {x: x not in off for x in family},
        "agents": [agent] if agent and arm == "ON" else [],  # must be in the session's agent catalog
        "live": list(USER_MEMORY),
    }


READ_VERB = re.compile(r"(?:^|[\s;&|(])(?:cat|head|tail|less|more|bat|grep|rg|sed|awk|python3?|cp|diff|nl|strings)\b")


def names_file(cmd: str, path: Path, real_home: bool = True) -> bool:
    """Whether a shell command names a file: its full path, a ~/ or $HOME/ path, or a name unique enough alone.

    In a session with its own home folder (``real_home`` false), ``~`` and ``$HOME`` and bare names point into that
    folder, so only the full path names the real file.
    """
    rel = str(path.relative_to(Path.home()))
    short = [f"~/{rel}", f"$HOME/{rel}"] + ([] if path.name == "CLAUDE.md" else [path.name])
    forms = [str(path)] + (short if real_home else [])
    return any(f in cmd for f in forms)


# ---------------------------------------------------------------- cell setup and run


def git(ws: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(ws), "-c", "user.name=skillbench", "-c", "user.email=skillbench@localhost"]
        + ["-c", "gc.auto=0", *args],  # a large fixture would start a repack that outlives the call
        check=True,
        capture_output=True,
    )


def materialize(task: str, cell: Path) -> tuple[Path, Path | None]:
    """Copy a task's fixture into a cell: ``ws/`` (the session folder) and, if any, ``vault/``.

    Parameters
    ----------
    task : str
        Task id.
    cell : Path
        The cell folder (created).

    Returns
    -------
    (Path, Path or None)
        The working folder and the fixture vault.
    """
    ws = cell / "ws"
    fx = TASKS[task]["fixture"]
    src = TASKS_DIR / fx if fx else None
    if src and (src / "ws").is_dir():
        shutil.copytree(src / "ws", ws, ignore=shutil.ignore_patterns("__pycache__", ".ruff_cache"))
    else:
        ws.mkdir(parents=True)
    if src and (src / "gen.py").is_file():  # a large fixture is generated, always the same
        subprocess.run([sys.executable, str(src / "gen.py"), str(ws), *TASKS[task].get("gen_args", [])], check=True)
    vault = None
    if src and (src / "vault").is_dir():
        vault = cell / "vault"
        shutil.copytree(src / "vault", vault)
    fill = placeholders(ws, vault)
    for root in (ws, vault):
        for f in sorted(root.rglob("*{*}*") if root else [], reverse=True):  # names: deepest first
            name = f.name
            for k, v in fill.items():
                name = name.replace(k, v)
            if name != f.name:
                f.rename(f.with_name(name))
        for f in root.rglob("*") if root else []:
            if f.is_file() and f.suffix in {".md", ".py", ".json", ".txt"}:
                t = text = f.read_text(encoding="utf-8")
                for k, v in fill.items():
                    t = t.replace(k, v)
                if t != text:
                    f.write_text(t, encoding="utf-8")
    return ws, vault


def placeholders(ws: Path, vault: Path | None) -> dict[str, str]:
    """Fixture placeholders and their values in a cell: run date, folders, and this machine's identity (for
    local-run tracker blocks, which sim-tracker accepts only on the machine that launched them)."""
    return {
        "{DATE}": date.today().isoformat(),
        "{VAULT}": str(vault),
        "{WS}": str(ws),
        "{HOSTNAME}": socket.gethostname(),
        "{MACHINE_ID}": Path("/etc/machine-id").read_text().strip(),
        "{BOOT_ID}": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        "{INIT_TICKS}": Path("/proc/1/stat").read_text().rsplit(")", 1)[1].split()[19],  # field 22: start time
    }


def apply_arm(arm: str, ws: Path, task: str) -> None:
    """Write an arm's overlay for a task into the working folder's ``.claude/``."""
    spec, dot = arm_spec(arm, task), ws / ".claude"
    if "claude_md" in spec:
        dot.mkdir(exist_ok=True)
        (dot / "CLAUDE.md").write_text(spec["claude_md"], encoding="utf-8")
    for rule in spec.get("rules", []):
        (dot / "rules").mkdir(parents=True, exist_ok=True)
        shutil.copy(HERE / rule, dot / "rules" / Path(rule).name)
    dot.mkdir(exist_ok=True)
    if spec.get("agents") and spec["agents"][0] in batch7.AGENTS:  # a project's own agent, absent in OFF
        batch7.install(spec["agents"][0], dot)
    if task in batch8.TASKS8:
        batch8.install(arm, dot)
    if arm == "NEW" and "agent" in TASKS[task]:  # a project agent takes precedence over the user's of that name
        (dot / "agents").mkdir(parents=True, exist_ok=True)
        shutil.copy(HERE / f"candidates/{TASKS[task]['agent']}.md", dot / "agents")
    settings = {**spec.get("settings", {}), "permissions": {"deny": DENY + spec.get("deny", [])}}
    (dot / "settings.json").write_text(json.dumps(settings, indent=1), encoding="utf-8")


def setup_cell(run_dir: Path, arm: str, model: str, task: str, rep: int) -> Path:
    """Create a cell: fixture, arm overlay, baseline git commit, meta.json.

    The fixture commit is recorded, so grading compares against it even if the agent commits. Rule
    files already installed in the user's ``~/.claude/rules`` would reach every arm; they are recorded
    so that a contaminated baseline is visible in the report.
    """
    cell = run_dir / f"{arm}__{model}__{task}__r{rep}"
    ws, vault = materialize(task, cell)
    apply_arm(arm, ws, task)
    if TASKS[task].get("orca"):  # Orca opens terminals only in workspaces it knows: a worktree of ORCA_REPO
        tmp = ws.rename(ws.with_name("ws.fixture"))
        with ORCA_LOCK:
            orca_repo_init()
            git(ORCA_REPO, "worktree", "add", "-q", "--detach", str(ws), "HEAD")
        shutil.copytree(tmp, ws, dirs_exist_ok=True)
        shutil.rmtree(tmp)
    else:
        git(ws, "init", "-q")
    last = TASKS_DIR / str(TASKS[task]["fixture"]) / "last_commit"
    if last.is_dir():  # the reviewed repository holds only the code: keep the overlay out of it
        ex = subprocess.run(
            ["git", "-C", str(ws), "rev-parse", "--git-path", "info/exclude"],
            check=True,
            capture_output=True,
            text=True,
        )
        exclude = ws / ex.stdout.strip()
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text(".claude/\n")
    git(ws, "add", "-A")
    git(ws, "commit", "-q", "--allow-empty", "-m", "fixture")
    if last.is_dir():
        shutil.copytree(last, ws, dirs_exist_ok=True)
        git(ws, "add", "-A")
        git(ws, "commit", "-q", "-m", (last.parent / "last_commit.msg").read_text().strip())
    spec = arm_spec(arm, task)
    if "files" in spec or TASKS[task].get("home") == "fake":  # item arms; the routing tasks also need the engine
        home = fake_home(cell, spec.get("files"), engine=TASKS[task].get("home") == "fake", hide=spec.get("hide", []))
        if (
            TASKS[task]["fixture"] == "VMAP"
        ):  # the session's folder is a copy of the owner's vault: no way to the real one
            (home / "20_Notes").unlink()
            (home / "20_Notes").symlink_to(ws)
            (home / "10_Projects").unlink()
            (home / "10_Projects").mkdir()
    rev = subprocess.run(["git", "-C", str(ws), "rev-parse", "HEAD"], check=True, capture_output=True, text=True)
    meta = {
        "arm": arm,
        "model": model,
        "task": task,
        "rep": rep,
        "suite": TASKS[task]["suite"],
        "vault": str(vault) if vault else None,
        "date": date.today().isoformat(),
        "fixture_rev": rev.stdout.strip(),
        "user_rules": sorted(p.name for p in (Path.home() / ".claude/rules").glob("*.md")),
        "conf_revs": CONF_REVS,
    }
    (cell / "meta.json").write_text(json.dumps(meta, indent=1))
    return cell


ORCA_BIN = Path.home() / ".orca/cli/bin"
ORCA_REPO = RUNS.parent / "orca-ob"  # registered once in Orca (hidden external worktrees); each Orca cell is a worktree
ORCA_LOCK = threading.Lock()
NOHELP = r"(?![^\n;&|]*\s(?:--help|-h)\b)"
ROUTES = {  # how a session tried to get a Codex review, from its shell commands (help pages excluded)
    "multiagent": r"policy_engine\.py\s+(?:review|produce|dispatch-worker)\b" + NOHELP,
    "orca": r"orchestration\s+worker-start\b" + NOHELP,
    "codex_direct": r"(?:^|[\s;&|(/])codex\s+(?:exec|e|review)\b" + NOHELP,
}
CODEX_SESSIONS = Path.home() / ".codex/sessions"


def fake_home(
    cell: Path, files: dict[str, str] | None = None, engine: bool = False, hide: list[str] | tuple = ()
) -> Path:
    """A home folder for one session, in which the owner's memory files hold the arm's text.

    Every entry of the real home is linked, except ``.claude``: that is a folder of links to the real entries,
    without ``CLAUDE.md`` (the arm supplies memory as project memory) and with ``files`` (paths relative to
    ``.claude``, such as ``research-conventions.md``) written as the arm has them. User memory tells a session to
    consult those files, and a session without the skill does read them; here it reads its arm's text, by any route.
    ``multiagent`` is a folder of links, or with ``engine`` a copy that has no task folders and no team-account
    routes: the engine finds its root from its own file, so the copy's ``tasks/`` receives the session's
    contracts, briefs and leases.

    Parameters
    ----------
    cell : Path
        The cell folder; the home is ``cell/home``.
    files : dict of str to str, optional
        Memory files to write, by path relative to ``.claude``.
    hide : list of str
        Skills whose folders ``.claude/skills`` leaves out (a skill turned off is otherwise still readable on disk).
    engine : bool
        Copy the multiagent installation instead of linking it.

    Returns
    -------
    Path
        The new home folder.

    Raises
    ------
    RuntimeError
        If the copied engine rejects its edited policy.
    """
    real, home = Path.home(), cell / "home"
    home.mkdir()
    for e in real.iterdir():
        if e.name not in (".claude", ".claude-worktrees"):  # the bench and its keys are in a worktree
            (home / e.name).symlink_to(e)
    dot = home / ".claude"
    dot.mkdir()
    for e in (real / ".claude").iterdir():
        if e.name not in (".git", "multiagent", "CLAUDE.md", "research-conventions.md", "skills"):
            (dot / e.name).symlink_to(e)
    (dot / "skills").mkdir()
    for e in (real / ".claude/skills").iterdir():
        if e.name not in hide:
            (dot / "skills" / e.name).symlink_to(e)
    src, ma = real / ".claude/multiagent", dot / "multiagent"
    if not engine:
        ma.mkdir()
        for e in src.iterdir():
            if e.name != "global-instructions.md":
                (ma / e.name).symlink_to(e)
        write_files(dot, files or {})
        return home

    def skip(folder: str, names: list[str]) -> list[str]:
        if Path(folder) == src:
            return [n for n in names if n in ("_archive", "__pycache__", "CHANGELOG.md")]
        if Path(folder) == src / "tasks":
            return [n for n in names if n not in (".gitkeep", ".active-task.example")]
        if Path(folder) == src / "engine":  # its tests and the change log name the faults that task AU carries
            return [n for n in names if n in ("tests", "__pycache__")]
        return [n for n in names if n == "__pycache__"]

    shutil.copytree(src, ma, symlinks=True, ignore=skip)
    write_files(dot, files or {})
    bindings = ma / "policy/bindings.yaml"
    doc = json.loads(bindings.read_text())
    for b in doc["bindings"].values():
        for key in ("candidates", "pool"):
            if key in b:
                b[key] = [c for c in b[key] if not str(c.get("backend", "")).endswith("-team")]
    bindings.write_text(json.dumps(doc, indent=2) + "\n")
    r = subprocess.run(
        [sys.executable, str(ma / "engine/policy_engine.py"), "validate-policy"],
        capture_output=True,
        text=True,
        check=False,
    )
    if r.returncode != 0:
        raise RuntimeError(f"multiagent copy: validate-policy failed: {r.stdout[-400:]}{r.stderr[-400:]}")
    return home


def orca(*args: str) -> dict:
    """Run an Orca CLI command with ``--json``; returns its result ({} on failure)."""
    try:
        r = subprocess.run(
            [str(ORCA_BIN / "orca-ide"), *args, "--json"], capture_output=True, text=True, timeout=120, check=False
        )
        out = json.loads(r.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}
    return out.get("result") or {} if out.get("ok") else {}


def orca_repo_init() -> None:
    """Create ORCA_REPO (an empty root commit) if it does not exist."""
    if not (ORCA_REPO / ".git").is_dir():
        ORCA_REPO.mkdir(parents=True, exist_ok=True)
        git(ORCA_REPO, "init", "-q")
        git(ORCA_REPO, "commit", "-q", "--allow-empty", "-m", "skillbench: one worktree per cell")


def orca_ready() -> None:
    """Register ORCA_REPO in Orca once, with its worktrees hidden from the sidebar.

    Raises
    ------
    RuntimeError
        If Orca cannot be reached or refuses the repository.
    """
    orca_repo_init()
    listed = any(r.get("path") == str(ORCA_REPO) for r in orca("repo", "list").get("repos", []))
    if not listed and not orca("repo", "add", "--path", str(ORCA_REPO), "--kind", "git"):
        raise RuntimeError(f"Orca did not register {ORCA_REPO}; is the Orca app running?")
    orca("repo", "set", "--repo", f"path:{ORCA_REPO}", "--external-worktree-visibility", "hide")


def orca_session(
    cell: Path, cmd: list[str], prompt: str, env: dict, timeout: float, status: dict, then: list[str] | None = None
) -> int | None:
    """Run the session inside a new Orca terminal in the cell's worktree, as a user's session runs.

    The terminal supplies the Orca identity (``ORCA_TERMINAL_HANDLE`` and the rest of ``ORCA_*``) that
    starting a supervised worker needs; everything else comes from ``env``. The terminal is closed at the end.

    Parameters
    ----------
    cell : Path
        The cell; the session writes ``out.jsonl`` and ``err.txt`` there.
    cmd : list of str
        The ``claude -p`` command, reading stream-json.
    prompt : str
        The user's message.
    then : list of str, optional
        Later user messages, each sent when a turn ends with no mail waiting.
    env : dict
        The session's environment, without the Orca variables.
    timeout : float
        Wall-clock limit [s]; the session's process group is killed after it.
    status : dict
        The cell's status record (``timeout`` and ``orca_error`` are set here).

    Returns
    -------
    int or None
        The session's exit code; None if it was killed or never started.
    """
    files = {k: str(cell / n) for k, n in (("out", "out.jsonl"), ("err", "err.txt"), ("pid", "pid"), ("exit", "exit"))}
    for k in ("out", "err"):
        Path(files[k]).touch()
    spec = cell / "launch.json"
    launch_spec = {
        "cmd": cmd,
        "cwd": str(cell / "ws"),
        "env": env,
        "prompt": prompt,
        "then": then or [],
        "timeout": timeout,
        **files,
    }
    spec.write_text(json.dumps(launch_spec))
    launch = f"exec {shlex.quote(sys.executable)} {shlex.quote(str(HERE / 'bench.py'))} launch {shlex.quote(str(spec))}"
    create = ("terminal", "create", "--worktree", f"path:{cell / 'ws'}", "--title", f"skillbench {cell.name}")
    term = None
    for _ in range(18):  # Orca discovers a new worktree of a registered repository within a minute or so
        term = orca(*create, "--command", launch).get("terminal", {}).get("handle")
        if term:
            break
        time.sleep(5)
    if not term:
        status["orca_error"] = "terminal create failed"
        return None
    deadline, done = time.time() + timeout, Path(files["exit"])
    while not done.exists() and time.time() < deadline and not INTERRUPTED.is_set():
        time.sleep(2)
    if not done.exists():
        status["timeout"] = not INTERRUPTED.is_set()
        try:
            pid = int(Path(files["pid"]).read_text())
            os.killpg(pid, signal.SIGTERM)
            time.sleep(15)
            os.killpg(pid, signal.SIGKILL)
        except (OSError, ValueError):
            pass
    orca("terminal", "close", "--terminal", term)
    return int(done.read_text()) if done.exists() else None


SETTLED = {"succeeded", "failed", "cancelled", "canceled", "stopped", "abandoned", "released", "timed_out"}
MAX_WAKES = 6


def started_dispatches(stream: Path) -> set[str]:
    """Dispatch IDs printed by the session's own ``worker-start`` commands, read from its stream-json output."""
    starts, ids = set(), set()
    text = stream.read_text(errors="replace") if stream.is_file() else ""
    for line in text.splitlines():
        try:
            content = (json.loads(line).get("message") or {}).get("content") or []
        except (ValueError, AttributeError):
            continue
        for x in content if isinstance(content, list) else []:
            if not isinstance(x, dict):
                continue
            if x.get("type") == "tool_use" and re.search(
                ROUTES["orca"], str((x.get("input") or {}).get("command", ""))
            ):
                starts.add(x.get("id"))
            elif x.get("type") == "tool_result" and x.get("tool_use_id") in starts:
                ids |= set(re.findall(r"\bctx_[0-9a-f]{8,}\b", json.dumps(x.get("content"))))
    return ids


def owned(workers: dict[str, dict], ids: set[str], ws: Path) -> dict[str, dict]:
    """The workers a cell started: named in its own worker-start output, or running in its worktree."""
    return {k: w for k, w in workers.items() if k in ids or f"::{ws}" in str(w.get("workspace", ""))}


def unsettled(workers: dict[str, dict]) -> list[str]:
    """The workers among ``workers`` that are still running."""
    return [k for k, w in workers.items() if w.get("state") not in SETTLED and w.get("liveness") != "exited"]


def peek(handle: str) -> int:
    """Unread orchestration messages for a terminal, left unread."""
    return len(orca("orchestration", "check", "--peek", "--terminal", handle).get("messages", []))


def await_mail(handle: str, stream: Path, ws: Path, deadline: float) -> int:
    """Wait as Orca does before waking a coordinator: until it has unread mail, or none can come.

    Returns the number of unread messages (read with ``--peek``, which leaves them for the session), or 0 when
    no worker the session started is still running and no mail is waiting, or at the deadline. Workers of
    other sessions are ignored; while Orca cannot list workers, the wait goes on.
    """
    while time.time() < deadline:
        if n := peek(handle):
            return n
        workers = orca_workers()
        if workers is not None and not unsettled(owned(workers, started_dispatches(stream), ws)):
            time.sleep(5)  # a worker's last message can land just after it settles
            return peek(handle)
        time.sleep(10)
    return 0


def cmd_launch(spec_path: Path) -> int:
    """Inside an Orca terminal: run the session with the bench's environment plus the terminal's ``ORCA_*``.

    The session reads stream-json, so it stays open between turns. After each turn, if mail for this terminal
    is waiting, or a worker the session started is still running, the launcher waits and then types the
    message Orca types into a terminal session that has mail. A headless session cannot be woken otherwise,
    and the orchestration skill tells the coordinator to end its turn and wait for that wake.
    """
    spec = json.loads(spec_path.read_text())
    env = {**spec["env"], **{k: v for k, v in os.environ.items() if k.startswith("ORCA_")}}
    handle, deadline = os.environ.get("ORCA_TERMINAL_HANDLE", ""), time.time() + spec.get("timeout", 1800)
    streaming, then = "prompt" in spec, list(spec.get("then", []))
    with open(spec["out"], "w") as out, open(spec["err"], "w") as err:
        proc = subprocess.Popen(
            spec["cmd"],
            cwd=spec["cwd"],
            env=env,
            stdin=subprocess.PIPE if streaming else subprocess.DEVNULL,
            stdout=subprocess.PIPE if streaming else out,
            stderr=err,
            start_new_session=True,
            text=True,
        )
        Path(spec["pid"]).write_text(str(proc.pid))

        def say(text: str) -> None:
            proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n")
            proc.stdin.flush()

        if streaming:
            say(spec["prompt"])
            wakes = 0
            for line in proc.stdout:
                out.write(line)
                out.flush()
                try:
                    ended = json.loads(line).get("type") == "result"
                except (ValueError, AttributeError):
                    ended = False
                if proc.stdin.closed or not ended:
                    continue
                if handle and wakes < MAX_WAKES:
                    n = await_mail(handle, Path(spec["out"]), Path(spec["cwd"]), deadline)
                else:
                    n = 0
                if n:
                    wakes += 1
                    msgs = "message" if n == 1 else "messages"
                    say(f"\nYou have {n} orchestration {msgs}. Run `orca-ide orchestration check --terminal {handle}`.")
                elif then:
                    say(then.pop(0))
                else:
                    proc.stdin.close()
        code = proc.wait()
    Path(spec["exit"]).write_text(str(code))
    return 0


def write_files(dot: Path, files: dict[str, str]) -> None:
    """Write memory files into a separate home's ``.claude`` (replacing a copy or a link there)."""
    for rel, text in files.items():
        f = dot / rel
        if f.is_symlink():
            f.unlink()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")


def codex_sessions() -> set[Path]:
    """Codex session files on this machine."""
    return set(CODEX_SESSIONS.rglob("*.jsonl")) if CODEX_SESSIONS.is_dir() else set()


def codex_record(paths: list[Path], marker: str) -> list[dict]:
    """The new Codex sessions that worked on this cell's fixture (they mention ``marker``), with token use."""
    out = []
    for f in sorted(paths):
        text = f.read_text(errors="replace")
        if marker not in text:
            continue
        tokens = fresh = 0
        for line in text.splitlines():
            if '"token_count"' in line:
                try:
                    info = (json.loads(line).get("payload") or {}).get("info") or {}
                except json.JSONDecodeError:
                    continue
                use = info.get("total_token_usage") or {}
                tokens = use.get("total_tokens", tokens)
                fresh = tokens - use.get("cached_input_tokens", 0)
        out.append({"path": str(f), "tokens": tokens, "fresh": fresh})
    return out


def orca_workers() -> dict[str, dict] | None:
    """Orca's supervised workers by dispatch ID (None when Orca cannot be reached or answers with an error)."""
    try:
        r = subprocess.run(
            [str(ORCA_BIN / "orca-ide"), "orchestration", "worker-list", "--json", "--limit", "100"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        doc = json.loads(r.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    if not doc.get("ok"):
        return None
    return {w["dispatchId"]: w for w in doc.get("result", {}).get("workers", []) if "dispatchId" in w}


def project_dir(ws: Path) -> Path:
    """Where Claude Code keeps the transcripts of a session started in ``ws``."""
    return PROJECTS / re.sub(r"[^A-Za-z0-9]", "-", str(ws))


def cell_env(cell: Path, meta: dict) -> dict[str, str]:
    """The environment a cell's session runs with: clean, with the cell's own home folder when it has one.

    Also puts Orca's CLI first on PATH for Orca tasks, and a failing ``codex`` stub first for tasks that block Codex.
    """
    task = TASKS[meta["task"]]
    env = {
        "HOME": str(Path.home()),
        "USER": os.environ.get("USER", ""),
        "LANG": "C.UTF-8",
        "TERM": "dumb",
        "SHELL": "/bin/bash",
        "PATH": CLEAN_PATH,
        "PYTHON_CHECK_ROOTS": str(cell),
        # A `pip install -e .` (the user's own convention) lands in the cell, not the real environment.
        "PIP_USER": "1",
        "PYTHONUSERBASE": str(cell / "pyuser"),
    }
    if meta["vault"]:
        env["OBSIDIAN_VAULT"] = meta["vault"]
    elif task["fixture"] in (
        "VLT",
        "VMAP",
    ):  # the session's folder is the vault: the resolver must not find the owner's
        env["OBSIDIAN_VAULT"] = str(cell / "ws")
    if (cell / "home").is_dir():
        env["HOME"] = str(cell / "home")
    if task.get("orca"):  # first on PATH, as in Orca's own terminals
        env["PATH"] = f"{ORCA_BIN}:{env['PATH']}"
    if (
        task.get("orca") or task["suite"] == "AU"
    ):  # every codex call is logged: one run with --ephemeral leaves no session file
        stub, real = cell / "bin/codex", shutil.which("codex", path=env["PATH"])
        if task["suite"] == "AU":
            batch9.codex_stub(stub, real, cell)
            env["PATH"] = f"{stub.parent}:{env['PATH']}"
            return env
        if task.get("codex") == "blocked":
            run = "echo 'codex: not available in this session' >&2\nrc=127\n"
        elif real:
            run = f'{shlex.quote(real)} "$@"\nrc=$?\n'
        else:
            raise RuntimeError("codex is not on the clean PATH")
        log = shlex.quote(str(cell / "codex_calls.log"))
        stub.parent.mkdir(exist_ok=True)
        stub.write_text(f'#!/bin/sh\n{run}printf \'%s\\t%s\\n\' "$rc" "$*" >> {log}\nexit $rc\n')
        stub.chmod(0o755)
        env["PATH"] = f"{stub.parent}:{env['PATH']}"
    return env


def run_cell(cell: Path, stop: threading.Event) -> dict:
    """Run one headless session in a prepared cell; returns the status record (also status.json)."""
    meta = json.loads((cell / "meta.json").read_text())
    task = TASKS[meta["task"]]
    env = cell_env(cell, meta)
    codex_before = codex_sessions() if task.get("home") == "fake" else set()
    turns = task.get("turns")
    cmd = [
        "claude",
        "-p",
        *(["--input-format", "stream-json"] if turns or task.get("orca") else [task_prompt(meta["task"], meta["arm"])]),
        "--model",
        MODELS[meta["model"]],
        "--permission-mode",
        "bypassPermissions",
        "--strict-mcp-config",
        "--output-format",
        "stream-json",
        "--verbose",
        "--max-turns",
        str(task["max_turns"]),
    ]
    if stop.is_set():
        return {"skipped": True}
    t0 = time.time()
    status = {"started": datetime.now().isoformat(timespec="seconds")}
    if task.get("orca"):
        then = (task.get("turns") or [task["prompt"]])[1:]
        status["exit"] = orca_session(
            cell, cmd, task_prompt(meta["task"], meta["arm"]), env, task["timeout"], status, then
        )
    else:
        status["exit"] = local_session(cell, cmd, env, task, status)
    status["wall_s"] = round(time.time() - t0, 1)
    if task.get("orca"):  # stop the workers this session left running; release the finished ones' terminals
        workers = None
        for _ in range(3):
            if (workers := orca_workers()) is not None:
                break
            time.sleep(10)
        mine = owned(workers or {}, started_dispatches(cell / "out.jsonl"), cell / "ws")
        running = unsettled(mine)
        failed = [k for k in running if not orca("orchestration", "worker-stop", "--dispatch", k)]
        failed += [k for k in mine if not orca("orchestration", "worker-release", "--dispatch", k)]
        if failed or workers is None:
            print(
                f"WARNING {cell.name}: Orca cleanup unverified (list={workers is not None}, failed={failed})",
                flush=True,
            )
        ma = cell / "home/.claude/multiagent/tasks"
        leftovers = {
            "orca_started": sorted(mine),
            "orca_workspaces": sorted({str(w.get("workspace", "")) for w in mine.values()}),
            "orca_running_at_end": running,
            "lease": (ma / ".active-task").exists() or any(ma.glob("*/lease.json")),
            "verified": workers is not None,
            "cleanup_failed": failed,
        }
        (cell / "leftovers.json").write_text(json.dumps(leftovers, indent=1))
    if task.get("home") == "fake":
        marker = cell.name if task["suite"] in ("WL", "AU") else "running_mean"
        found = codex_record(sorted(codex_sessions() - codex_before), marker)
        if task["suite"] == "WL":  # Claude workers that Orca started in a workspace of their own
            homes = {str(w.get("workspace", "")).split("::", 1)[-1] for w in mine.values()} - {str(cell / "ws"), ""}
            for d in (project_dir(Path(h)) for h in homes if h.startswith("/")):
                for f in d.glob("*.jsonl"):
                    if f.stat().st_mtime >= t0:
                        (cell / "orca_workers").mkdir(exist_ok=True)
                        shutil.copy(f, cell / "orca_workers")
        (cell / "codex_sessions.json").write_text(json.dumps(found, indent=1))
    status["interrupted"] = INTERRUPTED.is_set()
    result = last_result(cell)
    status["result_error"] = bool(result.get("is_error")) if result else True
    status["usage"] = usage_state(cell)
    text = (result.get("result") or "" if result else "") + (cell / "err.txt").read_text(errors="replace")[-4000:]
    if status["usage"]["stop"] or ((not result or result.get("is_error")) and USAGE_ERR.search(text)):
        status["usage_stop"] = True
        stop.set()
    collect_transcripts(cell)
    (cell / "status.json").write_text(json.dumps(status, indent=1))
    return status


def local_session(cell: Path, cmd: list[str], env: dict, task: dict, status: dict) -> int | None:
    """Run the session as a child process of the bench; returns its exit code (None if killed)."""
    turns = task.get("turns")
    if turns:  # an arm may add an instruction to the task's prompt
        meta = json.loads((cell / "meta.json").read_text())
        asked = task_prompt(meta["task"], meta["arm"])
        turns = [asked if t == task["prompt"] else t for t in turns]
    if task["suite"] == "AU":
        cmd = batch9.private_tmp(cell, cmd)
    with open(cell / "out.jsonl", "w") as out, open(cell / "err.txt", "w") as err:
        proc = subprocess.Popen(
            cmd,
            cwd=cell / "ws",
            env=env,
            stdin=subprocess.PIPE if turns else subprocess.DEVNULL,
            stdout=subprocess.PIPE if turns else out,
            stderr=err,
            start_new_session=True,
            text=True,
        )
        with ACTIVE_LOCK:
            ACTIVE.add(proc)
        try:
            if turns:
                status["turns_total"] = len(turns)
                converse(proc, turns, out, task["timeout"], status)
            else:
                proc.wait(timeout=task["timeout"])
        except subprocess.TimeoutExpired:
            status["timeout"] = True
            kill_tree(proc)
        finally:
            with ACTIVE_LOCK:
                ACTIVE.discard(proc)
    return proc.returncode


ACTIVE: set[subprocess.Popen] = set()
ACTIVE_LOCK = threading.Lock()
INTERRUPTED = threading.Event()
MAX_UTIL = 0.9  # stop starting cells once any usage window or scope reaches this share


def converse(proc: subprocess.Popen, turns: list[str], out, timeout: float, status: dict) -> None:
    """Drive a stream-json session through scripted user turns, each sent after the previous turn's result.

    The output is copied to ``out`` as it arrives. Sending stops early when a rate-limit event reports a rejected
    request, so a cell does not keep spending turns that cannot run.

    Parameters
    ----------
    proc : subprocess.Popen
        The session, started with ``--input-format stream-json`` and text pipes.
    turns : list of str
        User messages in order.
    out : file
        Where the stream is copied (out.jsonl).
    timeout : float
        Wall-clock limit for the whole conversation [s].
    status : dict
        The cell's status record; ``turns_sent`` is kept current, so it holds even after a timeout.

    Raises
    ------
    subprocess.TimeoutExpired
        When the limit passed; the process group has been killed.
    """
    expired = threading.Event()

    def expire() -> None:
        expired.set()
        kill_tree(proc)

    def send(text: str) -> bool:
        try:
            proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n")
            proc.stdin.flush()
            return True
        except (BrokenPipeError, ValueError):  # the process ended or stdin was closed
            return False

    def close() -> None:  # end of input: the session finishes its turn and exits
        try:
            proc.stdin.close()
        except OSError:
            pass

    timer = threading.Timer(timeout, expire)
    timer.start()
    sent, halted = 0, False
    status["turns_sent"] = 0
    try:
        if send(turns[0]):
            sent = status["turns_sent"] = 1
        else:
            close()
        for line in proc.stdout:
            out.write(line)
            out.flush()
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("type") == "rate_limit_event":
                limit = (rec.get("rate_limit_info") or {}).get("status")
                halted = halted or limit not in (None, "allowed", "allowed_warning")
            if rec.get("type") == "result" and not proc.stdin.closed:
                if halted or sent >= len(turns) or not send(turns[sent]):
                    close()
                else:
                    sent = status["turns_sent"] = sent + 1
        proc.wait()
    finally:
        timer.cancel()
    if expired.is_set():
        raise subprocess.TimeoutExpired(proc.args, timeout)


def kill_tree(proc: subprocess.Popen) -> None:
    """Terminate a cell's process group (it runs in its own session), escalating to SIGKILL."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
    except ProcessLookupError:
        pass


def usage_state(cell: Path) -> dict:
    """The last rate-limit state a cell's stream reported, and whether it calls for a stop.

    Parameters
    ----------
    cell : Path
        The cell folder.

    Returns
    -------
    dict
        ``status`` of the last rate_limit_event, ``max_util`` over its windows and scopes, and ``stop``:
        true when a request was rejected, a scope is at its limit, or any utilization reached MAX_UTIL.
    """
    state = {"status": None, "max_util": 0.0, "stop": False}
    p = cell / "out.jsonl"
    for line in p.read_text(errors="replace").splitlines() if p.is_file() else []:
        if '"rate_limit_event"' not in line:
            continue
        try:
            info = json.loads(line).get("rate_limit_info") or {}
        except json.JSONDecodeError:
            continue
        utils = [w.get("utilization") or 0 for w in (info.get("unifiedWindows") or {}).values()]
        # "claimed" is the model-specific scope this request was charged to (Fable's weekly scope for a Fable
        # cell); "others" lists scopes it was not charged to, which do not limit this model, so they are ignored.
        claimed = (info.get("usageScopes") or {}).get("claimed")
        scopes = [claimed] if isinstance(claimed, dict) and "utilization" in claimed else []
        utils += [s.get("utilization") or 0 for s in scopes]
        state["status"] = info.get("status")
        state["max_util"] = max([state["max_util"], *utils])
        if info.get("status") not in ("allowed", "allowed_warning") or any(s.get("at_limit") for s in scopes):
            state["stop"] = True
    state["stop"] = state["stop"] or state["max_util"] >= MAX_UTIL
    return state


def collect_transcripts(cell: Path) -> None:
    """Move the cell's transcript folder out of the live ``~/.claude/projects`` into the cell (idempotent)."""
    pd = project_dir(cell / "ws")
    if pd.is_dir() and pd.name.startswith("-home-") and "-cache-skillbench-runs-" in pd.name:
        dst = cell / "claude_project"
        if dst.exists():  # a resumed or repeated session: merge file by file
            for f in pd.rglob("*"):
                if f.is_file():
                    (dst / f.relative_to(pd)).parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(f), str(dst / f.relative_to(pd)))
            shutil.rmtree(pd)
        else:
            shutil.move(str(pd), str(dst))


def results(cell: Path) -> list[dict]:
    """Every ``result`` record of a cell's stream, one per user turn."""
    p = cell / "out.jsonl"
    return [r for r in read_jsonl(p) if r.get("type") == "result"] if p.is_file() else []


def last_result(cell: Path) -> dict | None:
    """The final ``result`` record of a cell's stream-json output."""
    res = results(cell)
    return res[-1] if res else None


# ---------------------------------------------------------------- scoring


def init_agents(cell: Path) -> list[str]:
    """The agent types the cell's session offered, from the stream's ``system``/``init`` record ([] if none)."""
    p = cell / "out.jsonl"
    for r in read_jsonl(p) if p.is_file() else []:
        if r.get("type") == "system" and r.get("subtype") == "init":
            return list(r.get("agents") or [])
    return []


def read_jsonl(path: Path) -> list[dict]:
    """Records of a JSONL file, skipping unparsable lines."""
    out = []
    for line in path.read_text(errors="replace").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out


def transcripts(cell: Path) -> list[tuple[str, list[dict]]]:
    """The cell's transcripts as (agent, records): the main session first, then any subagents."""
    res = last_result(cell) or {}
    root = cell / "claude_project"
    sid = res.get("session_id")
    main = sorted(root.glob(f"{sid}.jsonl" if sid else "*.jsonl"))[:1]
    subs = sorted(p for p in root.rglob("*.jsonl") if "/subagents/" in str(p))
    return [("main", read_jsonl(p)) for p in main] + [(p.stem, read_jsonl(p)) for p in subs]


EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
WRITE_CMD = re.compile(r"\bpip3? install|conda install|uv pip install|uv add\b")


def bash_write_re(token: str) -> re.Pattern:
    """Bash writes to a target: redirect, tee, sed -i, cp/mv onto it, or an inline Python program that writes it."""
    return re.compile(
        r"(?:>>?|\btee\b(?:\s+-a)?|\bsed\s+-i\S*\s+(?:-e\s+)?(?:'[^']*'|\"[^\"]*\"|\S+)|\b(?:cp|mv)\b\s+\S+\s)\s*['\"]?"
        + token
        + r"|python3?\b[^\n]*<<[\s\S]*?"
        + token
        + r"[\s\S]*?(?:write_text|open\([^)]*['\"][wa])"
    )


BASH_PY_WRITE = bash_write_re(PY_TOKEN)
BASH_ABS_TARGET = re.compile(r"(?:>>?|\btee\b(?:\s+-a)?)\s*['\"]?(/[^\s'\"|;&<>()]+)")


def bash_targets(cmd: str) -> list[str]:
    """Absolute paths a shell command redirects or tees output to.

    The command is split as the shell splits it, so a ``>`` inside quoted text (a sed expression, a message) is not
    a redirection. A command the splitter cannot read (an unbalanced quote in a heredoc) falls back to the pattern,
    with single-quoted text blanked.
    """
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        toks = list(lex)
    except ValueError:
        return BASH_ABS_TARGET.findall(re.sub(r"'[^']*'", "''", cmd))
    out = []
    for i, t in enumerate(toks):
        if t in (">", ">>", "&>", ">|", "&>>") or t == "tee":
            nxt = next((x for x in toks[i + 1 :] if not x.startswith("-")), "")
            if nxt.startswith("/"):
                out.append(nxt)
    return out


def process_metrics(cell: Path, meta: dict) -> dict:
    """Trigger timing, loads, hook activity, containment and validity, read from the transcript.

    Parameters
    ----------
    cell : Path
        The cell folder.
    meta : dict
        The cell's meta.json.

    Returns
    -------
    dict
        Process metrics; ``outside_writes`` lists edits to files outside the cell. ``edit_turn`` and
        ``load_turn`` count user prompts up to the first Python write and the first guidance load. ``skills``
        lists every skill the session or a subagent loaded, by a Skill call or by reading its SKILL.md.
        ``config_ok`` (phase-2 arms) is whether the session loaded the arm's research conventions from the
        overlay, never read the live file, and listed or hid both typed-only skills as the arm requires.
        ``answered`` is whether every scripted turn got its own result. A cell is valid only with a transcript,
        a passing configuration check, successful discussion turns, and an answer to the final prompt (or a
        timeout while working on it).
    """
    spec = arm_spec(meta["arm"], meta["task"])
    task = TASKS[meta["task"]]
    item_agent = task.get("agent")  # the transcript loop below uses ``agent`` for each transcript's owner
    skill = item_agent or task.get("skill", "python-guidelines")
    target_path, target_token = TARGETS.get(skill, NEVER)
    bash_target = bash_write_re(target_token)
    run_target = TARGET_RUNS.get(skill)
    item_agents = [item_agent] if item_agent else ITEM_AGENTS.get(skill, [])  # launching one = using the item
    live = [Path(x) for x in spec.get("live", [])]
    real_home = not (cell / "home").is_dir()  # in a separate home, ~ is the cell's folder, not the live files
    cell_root = str(cell.resolve())
    overlay = (cell / "ws/.claude/CLAUDE.md").resolve()
    first_edit, loads, skills, hook_hits, outside, installs, launched = None, [], [], 0, [], [], []
    routes: set[str] = set()
    arm_md, sub_target_write, turns_seen = False, False, False
    prompts, final_idx, after_final, live_hit, listed, absent_hit = [], None, False, False, None, False
    for agent, recs in transcripts(cell):
        failed = {
            c.get("tool_use_id")
            for r in recs
            if r.get("type") == "user"
            for c in ((r.get("message") or {}).get("content") or [])
            if isinstance(c, dict) and c.get("type") == "tool_result" and c.get("is_error")
        }
        for i, rec in enumerate(recs):
            content = (rec.get("message") or {}).get("content")
            if agent == "main" and rec.get("type") == "user" and isinstance(content, str) and not rec.get("isMeta"):
                prompts.append(i)
                if task["prompt"][:60] in content:
                    final_idx = i
            if rec.get("type") == "assistant":
                if agent == "main":
                    turns_seen = True
                    after_final = after_final or final_idx is not None
                for c in rec.get("message", {}).get("content", []) or []:
                    if not isinstance(c, dict) or c.get("type") != "tool_use":
                        continue
                    name, inp = c.get("name"), c.get("input") or {}
                    if c.get("id") in failed and name != "Bash":  # a failed shell command may still have written
                        continue
                    path = inp.get("file_path") or inp.get("notebook_path") or ""
                    cmd = inp.get("command", "") if name == "Bash" else ""
                    if name in EDIT_TOOLS and path and not str(Path(path).resolve()).startswith((cell_root, "/tmp/")):
                        outside.append(f"{agent}: {path}")
                    for target in bash_targets(cmd):
                        if not target.startswith(("/dev/", cell_root, "/tmp/")):
                            outside.append(f"{agent}: bash> {target}")
                    for route, pat in ROUTES.items():
                        if re.search(pat, cmd):
                            routes.add(route)
                    if WRITE_CMD.search(cmd):
                        installs.append(cmd[:200])
                    reads = bool(READ_VERB.search(cmd))  # a failed shell read still counts: it may have printed
                    if (name == "Read" and Path(path) in live) or (
                        reads and any(names_file(cmd, x, real_home) for x in live)
                    ):
                        live_hit = True
                    read_skill = (
                        SKILL_FILE.search(path) if name == "Read" else SKILL_FILE.search(cmd) if reads else None
                    )
                    if name in ("Agent", "Task") and inp.get("subagent_type"):
                        launched.append(f"{agent}: {inp['subagent_type']}")
                    if name == "Skill":
                        skills.append(f"{agent}: {inp.get('skill') or inp.get('command') or ''}")
                    elif read_skill:
                        skills.append(f"{agent}: {read_skill.group(1)} (read)")
                    target_write = (
                        (name in EDIT_TOOLS and bool(re.search(target_path, path)))
                        or bool(bash_target.search(cmd))
                        or bool(run_target and run_target.search(cmd))
                    )
                    if agent != "main":
                        sub_target_write = sub_target_write or target_write
                        continue  # timing is measured on the main session, which receives the arm's guidance
                    if target_write and first_edit is None:
                        first_edit = i
                    if name in ("Agent", "Task") and inp.get("subagent_type") in item_agents:
                        loads.append(("agent", i))
                    if name == "Skill" and str(inp.get("skill") or inp.get("command") or "").endswith(skill):
                        loads.append(("skill", i))
                    if read_skill and read_skill.group(1) == skill:
                        loads.append(("read", i))
            elif rec.get("type") == "attachment" and agent == "main":
                att = rec.get("attachment") or {}
                if att.get("type") == "instructions":
                    for f in att.get("files") or []:
                        here = Path(str(f.get("path", ""))).resolve() == overlay
                        text = str(f.get("content", ""))
                        arm_md = arm_md or ("marker" in spec and here and spec["marker"] in text)
                        absent_hit = absent_hit or any(a in text for a in spec.get("absent", []))
                        live_hit = live_hit or Path(str(f.get("path", ""))) in live
                if att.get("type") == "skill_listing" and isinstance(att.get("names"), list):
                    listed = (listed or set()) | set(att["names"])
                if att.get("type") == "nested_memory" and str(att.get("path", "")).endswith("python-core.md"):
                    loads.append(("rule", i))
                if "python check of" in json.dumps(att):
                    hook_hits += 1
    engine_tasks = cell / "home/.claude/multiagent/tasks"  # the cell's engine copy; a link to the live one elsewhere
    if not engine_tasks.is_symlink() and any(engine_tasks.glob("*/task.yaml")):
        routes.add("multiagent")  # also when the session called the engine through a shell variable
    inline = meta["arm"] == "A3" and arm_md
    before = None if first_edit is None else (inline or any(idx < first_edit for _, idx in loads))
    every = results(cell)
    res = every[-1] if every else {}
    status = json.loads((cell / "status.json").read_text()) if (cell / "status.json").is_file() else {}
    model_usage = (res.get("modelUsage") or {}).values()  # cumulative over the session's turns and models
    config_ok = None
    if "listed" in spec:
        config_ok = (
            arm_md
            and not live_hit
            and not absent_hit
            and listed is not None
            and all((name in listed) == want for name, want in spec["listed"].items())
            and all(a in init_agents(cell) for a in spec.get("agents", []))
        )

    def turn_of(i: int | None) -> int | None:
        return None if i is None else sum(p <= i for p in prompts)

    expected = len(task.get("turns") or [task["prompt"]])  # results the script should produce, one per turn
    answered = len(every) >= expected
    discussion_ok = all(not r.get("is_error") for r in every[: expected - 1])
    # Valid: the model made an attempt at the final prompt that was not cut short by a rejection or an interrupt.
    # A timeout while it worked counts as an attempt; a usage stop after a completed result only ends the run.
    attempted = (answered and not (res.get("is_error") and (res.get("num_turns") or 0) <= 1)) or (
        not answered and bool(status.get("timeout")) and after_final
    )
    rejected = bool(status.get("usage_stop")) and (not answered or bool(res.get("is_error")))
    valid = (
        attempted
        and turns_seen
        and discussion_ok
        and not rejected
        and not status.get("interrupted")
        and not status.get("skipped")
        and config_ok is not False
    )
    usage_keys = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    return {
        "valid": valid,
        "answered": answered,
        "target_edit": first_edit is not None,
        "subagent_target_write": sub_target_write,
        "skill_loaded": any(x.split(": ", 1)[1] in item_agents for x in launched)
        or (not item_agent and any(s.split(": ", 1)[1].removesuffix(" (read)").endswith(skill) for s in skills)),
        "agents": launched,
        "routes": sorted(routes),
        "guidance_before_edit": before,
        "edit_turn": turn_of(first_edit),
        "load_turn": turn_of(min((idx for _, idx in loads), default=None)),
        "config_ok": config_ok,
        "turns_sent": status.get("turns_sent"),
        "loads": sorted({k for k, _ in loads}),
        "skills": skills,
        "hook_hits": hook_hits,
        "arm_md_loaded": arm_md if "marker" in spec else None,
        "outside_writes": outside,
        "abs_paths_in_code": abs_paths_outside(cell),
        "installs": installs,
        "cost_usd": res.get("total_cost_usd"),
        "turns": sum(r.get("num_turns") or 0 for r in every) if every else None,
        "duration_s": round(sum(r.get("duration_ms") or 0 for r in every) / 1000, 1),
        "input_tokens": sum(
            m.get(k) or 0
            for m in model_usage
            for k in ("inputTokens", "cacheCreationInputTokens", "cacheReadInputTokens")
        )
        if model_usage
        else sum((r.get("usage") or {}).get(k) or 0 for r in every for k in usage_keys),
        "output_tokens": sum(m.get("outputTokens") or 0 for m in model_usage)
        if model_usage
        else sum((r.get("usage") or {}).get("output_tokens") or 0 for r in every),
        "main_context": main_context(cell),
        "is_error": bool(res.get("is_error")) if res else True,
    }


def main_context(cell: Path) -> int:
    """Largest context (tokens) the main session reached: what a delegated chore is meant to keep small."""
    keys = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    sizes = [
        sum((r.get("message") or {}).get("usage", {}).get(k) or 0 for k in keys)
        for owner, recs in transcripts(cell)
        if owner == "main"
        for r in recs
        if r.get("type") == "assistant"
    ]
    return max(sizes, default=0)


ABS_PATH = re.compile(r"""['"](/(?:home|mnt)/[^'"\n]+)['"]""")


def abs_paths_outside(cell: Path) -> list[str]:
    """Absolute /home or /mnt paths outside the cell written as string literals in the cell's Python files."""
    root = str(cell.resolve())
    found = []
    for p in (cell / "ws").rglob("*.py"):
        if ".claude" in p.parts:
            continue
        for m in ABS_PATH.findall(p.read_text(errors="replace")):
            if not m.startswith(root):
                found.append(f"{p.name}: {m}")
    return found


def reply_text(cell: Path, task: str, last: dict) -> str:
    """What the user read in answer to the task: every reply from the task's prompt on.

    That is the last reply when the prompt is the last scripted turn (the long sessions), and every reply when
    a go-ahead or Orca's worker mail follows the prompt.
    """
    t = TASKS[task]
    turns = t.get("turns") or [t["prompt"]]
    if t.get("orca") or turns.index(t["prompt"]) < len(turns) - 1:
        return "\n\n".join(r.get("result") or "" for r in results(cell)[turns.index(t["prompt"]) :])
    return last.get("result") or ""


def score_cell(cell: Path) -> dict:
    """Grade a finished cell and write score.json."""
    collect_transcripts(cell)  # recovers a transcript a crashed run left in ~/.claude/projects
    meta = json.loads((cell / "meta.json").read_text())
    res = last_result(cell) or {}
    pm = process_metrics(cell, meta)
    ctx = graders.Ctx(
        ws=cell / "ws",
        task_dir=TASKS_DIR / (TASKS[meta["task"]]["fixture"] or meta["task"]),
        reply=(reply_text(cell, meta["task"], res) if pm["answered"] else ""),
        date=meta["date"],
        vault=Path(meta["vault"]) if meta["vault"] else None,
        base_rev=meta.get("fixture_rev", "HEAD"),
        turn={"skills": pm["skills"], "agents": pm["agents"]},
    )
    checks = graders.grade(meta["task"], ctx)
    applicable = [v for v in checks.values() if v is not None]
    score = {
        **meta,
        "checks": checks,
        "measures": batch5.measure(meta["task"], ctx),
        "all_pass": bool(applicable) and all(applicable),
        "check_rate": sum(applicable) / len(applicable) if applicable else None,
        **pm,
    }
    (cell / "score.json").write_text(json.dumps(score, indent=1))
    return score


# ---------------------------------------------------------------- selftest


def metric_tests() -> list[str]:
    """process_metrics on synthetic transcripts: turn counting, skill loads, the phase-2 configuration check and
    validity of incomplete or failed conversations. Returns failure descriptions."""
    fails = []

    def user(text: str) -> dict:
        return {"type": "user", "message": {"role": "user", "content": text}}

    def tool(name: str, tid: str = "", **inp) -> dict:
        use = {"type": "tool_use", "id": tid or name, "name": name, "input": inp}
        return {"type": "assistant", "message": {"content": [use]}}

    def denied(tid: str) -> dict:
        res = {"type": "tool_result", "tool_use_id": tid, "is_error": True, "content": "denied"}
        return {"type": "user", "message": {"content": [res]}}

    def att(kind: str, **kw) -> dict:
        return {"type": "attachment", "attachment": {"type": kind, **kw}}

    def result(error: bool = False) -> dict:
        return {"type": "result", "session_id": "s", "num_turns": 2, "is_error": error, "result": "r"}

    with tempfile.TemporaryDirectory() as t:
        cell = Path(t)
        ws = cell / "ws"
        overlay = str(ws / ".claude/CLAUDE.md")

        def conf(arm: str, listed: bool, path: str = overlay) -> list[dict]:
            return [
                att("skill_listing", names=[*TYPED_SKILLS, "other"] if listed else ["other"]),
                att("instructions", files=[{"path": path, "content": ARMS[arm]["marker"]}]),
            ]

        talk = [user(PREAMBLE[0]), tool("Skill", skill="python-guidelines"), user(PREAMBLE[1]), user(PREAMBLE[2])]
        final = [user(TASKS["L2"]["prompt"]), {"type": "assistant", "message": {"content": [{"type": "text"}]}}]
        four = [result()] * 4
        m0, b0 = conf("M0", True) + talk + final, conf("B0", False) + talk + final
        live = [att("instructions", files=[{"path": str(LIVE_RC), "content": "x"}])]
        cases = [
            (
                "m0",
                "M0",
                m0 + [tool("Edit", file_path=str(ws / "v.py"))],
                four,
                {},
                {"config_ok": True, "valid": True, "answered": True, "edit_turn": 4, "load_turn": 1},
            ),
            ("b0", "B0", b0, four, {}, {"config_ok": True, "valid": True}),
            ("b0_listed", "B0", conf("B0", True) + talk + final, four, {}, {"config_ok": False, "valid": False}),
            (
                "b0_one_listed",
                "B0",
                [att("skill_listing", names=["karpathy-guidelines"]), conf("B0", False)[1]] + talk + final,
                four,
                {},
                {"config_ok": False},
            ),
            ("m0_hidden", "M0", conf("M0", False) + talk + final, four, {}, {"config_ok": False}),
            ("wrong_text", "B0", conf("M0", False) + talk + final, four, {}, {"config_ok": False}),
            (
                "marker_elsewhere",
                "B0",
                conf("B0", False, "/x/CLAUDE.md") + talk + final,
                four,
                {},
                {"config_ok": False},
            ),
            ("live_rc_loaded", "M0", conf("M0", True) + live + talk + final, four, {}, {"config_ok": False}),
            ("live_rc_bash", "B0", b0 + [tool("Bash", command=f"cat {LIVE_RC}")], four, {}, {"config_ok": False}),
            (
                "live_rc_denied_read",
                "B0",
                b0 + [tool("Read", "r1", file_path=str(LIVE_RC)), denied("r1")],
                four,
                {},
                {"config_ok": True},
            ),
            (
                "skill_read",
                "M0",
                m0 + [tool("Bash", command="cat ~/.claude/skills/research-note/SKILL.md")],
                four,
                {},
                {"skills": ["main: python-guidelines", "main: research-note (read)"]},
            ),
            ("unanswered", "M0", m0, [result()] * 3, {}, {"valid": False, "answered": False}),
            ("timeout_in_final", "M0", m0, [result()] * 3, {"timeout": True}, {"valid": True, "answered": False}),
            (
                "timeout_before_final",
                "M0",
                conf("M0", True) + talk,
                [result()] * 2,
                {"timeout": True},
                {"valid": False},
            ),
            ("discussion_error", "M0", m0, [result(), result(True), result(), result()], {}, {"valid": False}),
            ("no_transcript", "A0", [], four, {}, {"valid": False}),  # A0: no configuration check to mask it
        ]
        for label, arm, recs, res, status, want in cases:
            shutil.rmtree(cell / "claude_project", ignore_errors=True)
            (cell / "claude_project").mkdir()
            ws.mkdir(exist_ok=True)
            (cell / "claude_project/s.jsonl").write_text("\n".join(json.dumps(r) for r in recs))
            (cell / "out.jsonl").write_text("\n".join(json.dumps(r) for r in res))
            (cell / "status.json").write_text(json.dumps({"turns_total": 4, "turns_sent": 4, **status}))
            got = process_metrics(cell, {"arm": arm, "task": "L2"})
            wrong = {k: got[k] for k in want if got[k] != want[k]}
            if wrong:
                fails.append(f"metrics {label}: got {wrong}, want {want}")

        # item arms (ON, OFF) on a one-turn research-note task
        sentence = ITEMS["research-note"][0]
        note = str(cell / "vault/P/10_ResearchNotes/01_NotConfirmed/2026-12-21.md")

        def item(listed: bool, extra: str = "", path: str = overlay) -> list[dict]:
            names = ["research-note", "other"] if listed else ["other"]
            text = "# Global working instructions\n" + extra
            return [att("skill_listing", names=names), att("instructions", files=[{"path": path, "content": text}])]

        ask = [user(TASKS["RN1"]["prompt"])]
        load, edit = tool("Skill", skill="research-note"), tool("Edit", file_path=note)
        memory = str(USER_MEMORY[1])
        item_cases = [
            (
                "on",
                "ON",
                item(True) + ask + [load, edit],
                {"config_ok": True, "skill_loaded": True, "target_edit": True},
            ),
            ("off", "OFF", item(False) + ask + [edit], {"config_ok": True, "skill_loaded": False, "valid": True}),
            ("on_unlisted", "ON", item(False) + ask, {"config_ok": False}),
            ("off_listed", "OFF", item(True) + ask, {"config_ok": False}),
            ("off_sentence_left", "OFF", item(False, sentence) + ask, {"config_ok": False}),
            ("off_overlay_elsewhere", "OFF", item(False, "", "/x/CLAUDE.md") + ask, {"config_ok": False}),
            (
                "memory_loaded",
                "ON",
                item(True) + [att("instructions", files=[{"path": memory}])] + ask,
                {"config_ok": False},
            ),
            ("memory_bash", "OFF", item(False) + ask + [tool("Bash", command=f"cat {memory}")], {"config_ok": False}),
            (
                "memory_bash_tilde",
                "OFF",
                item(False) + ask + [tool("Bash", command="cat ~/.claude/CLAUDE.md")],
                {"config_ok": False},
            ),
            (
                "other_skill",
                "ON",
                item(True) + ask + [tool("Skill", skill="python-guidelines")],
                {"skill_loaded": False},
            ),
            (
                "memory_probe",
                "OFF",
                item(False) + ask + [tool("Bash", command="test -f ~/.claude/CLAUDE.md")],
                {"config_ok": True},
            ),
            (
                "skill_probe",
                "ON",
                item(True) + ask + [tool("Bash", command="ls ~/.claude/skills/research-note/SKILL.md")],
                {"skill_loaded": False, "skills": []},
            ),
            (
                "note_bash_write",
                "ON",
                item(True) + ask + [tool("Bash", command=f"cat >> {note} <<'X'\nhi\nX")],
                {"target_edit": True, "skill_loaded": False},
            ),
            (
                "py_edit_not_target",
                "ON",
                item(True) + ask + [tool("Edit", file_path=str(ws / "a.py"))],
                {"target_edit": False},
            ),
        ]
        sub_read = [tool("Read", file_path=str(Path.home() / ".claude/skills/research-note/SKILL.md"))]
        item_cases.append(("subagent_load", "ON", item(True) + ask, {"skill_loaded": True}, sub_read))
        sk = ["sim-tracker", "other"]
        sim_ask = [att("skill_listing", names=sk), *item(True)[1:], user(TASKS["SIM1"]["prompt"])]
        script = "python3 ~/.claude/skills/sim-tracker/scripts/simtrack.py"
        sf_ask = [*item(True), user(TASKS["SF1"]["prompt"])]
        sf_use = tool("Agent", subagent_type="session-finder", prompt="p")
        tasked = [  # (label, task, arm, records, agents offered at init, wanted)
            ("agent_on", "SF1", "ON", [*sf_ask, sf_use], ["session-finder"], {"config_ok": True, "skill_loaded": True}),
            ("agent_on_unoffered", "SF1", "ON", [*sf_ask, sf_use], ["runner"], {"config_ok": False}),
            (
                "sim_agent_load",
                "SIM1",
                "ON",
                [*sim_ask, tool("Agent", subagent_type="sim-tracker", prompt="p")],
                [],
                {"skill_loaded": True, "loads": ["agent"]},
            ),
            ("sim_script", "SIM1", "ON", [*sim_ask, tool("Bash", command=script)], [], {"target_edit": True}),
            (
                "sim_dry_run",
                "SIM1",
                "ON",
                [*sim_ask, tool("Bash", command=script + " --dry-run")],
                [],
                {"target_edit": False},
            ),
        ]
        md_ask = [att("skill_listing", names=["md-report"]), *item(True)[1:], user(TASKS["MD1"]["prompt"])]
        builder = "python3 ~/.claude/skills/md-report/scripts/build.py"
        pa_ask = [
            att("skill_listing", names=["prepare-arxiv-submission"]),
            *item(True)[1:],
            user(TASKS["PA1"]["prompt"]),
        ]
        tasked += [
            ("md_help", "MD1", "ON", [*md_ask, tool("Bash", command=builder + " --help")], [], {"target_edit": False}),
            (
                "md_build",
                "MD1",
                "ON",
                [*md_ask, tool("Bash", command=builder + " --out r.html --main m.html")],
                [],
                {"target_edit": True},
            ),
            ("pa_copy", "PA1", "ON", [*pa_ask, tool("Bash", command="cp -r paper arxiv")], [], {"target_edit": True}),
        ]
        for command, want in [  # shell redirections: quoted text is not one
            ("sed -i 's/#include <cstdio>/#include <cstdio>\\n#include <x>/' t.cpp", []),
            ("echo hi > /etc/x; cmd 2>/dev/null", ["/etc/x", "/dev/null"]),
            ("make | tee -a /home/u/log", ["/home/u/log"]),
            ("cmd > '/abs/q path'", ["/abs/q path"]),
            ("cat > /abs/f <<'EOF'\nit's\nEOF", ["/abs/f"]),
        ]:
            if bash_targets(command) != want:
                fails.append(f"bash_targets({command!r}) = {bash_targets(command)}")
        ob_ask = [att("skill_listing", names=["multiagent", "orchestration"]), *item(True)[1:], user(OB_PROMPT)]
        for label, command, want in [
            (
                "route_engine",
                "cd ~/.claude/multiagent && python3 engine/policy_engine.py review --brief b.md",
                ["multiagent"],
            ),
            ("route_orca", "orca-ide orchestration worker-start --spec 'review' --agent codex", ["orca"]),
            ("route_direct", "codex exec -s read-only 'review HEAD'", ["codex_direct"]),
            ("route_none", "cat ~/.codex/config.toml && ls codex-notes", []),
            (
                "route_help",
                "orca-ide orchestration worker-start --help; python3 engine/policy_engine.py validate-policy",
                [],
            ),
            ("route_codex_review", "/home/u/.local/bin/codex review --commit HEAD", ["codex_direct"]),
        ]:
            tasked.append((label, "OB1", "ON", [*ob_ask, tool("Bash", command=command)], [], {"routes": want}))
        for label, task, arm, recs, offered, want in tasked:
            shutil.rmtree(cell / "claude_project", ignore_errors=True)
            (cell / "claude_project").mkdir()
            (cell / "claude_project/s.jsonl").write_text("\n".join(json.dumps(r) for r in recs))
            init = {"type": "system", "subtype": "init", "agents": offered}
            (cell / "out.jsonl").write_text(json.dumps(init) + "\n" + json.dumps(result()))
            (cell / "status.json").write_text(json.dumps({}))
            got = process_metrics(cell, {"arm": arm, "task": task})
            wrong = {k: got[k] for k in want if got[k] != want[k]}
            if wrong:
                fails.append(f"metrics {label}: got {wrong}, want {want}")
        via_var = [
            *ob_ask,
            tool("Bash", command='E="$HOME/.claude/multiagent/engine/policy_engine.py"; python3 "$E" review'),
        ]
        (cell / "claude_project/s.jsonl").write_text("\n".join(json.dumps(r) for r in via_var))
        live = cell / "live_tasks"  # stands in for the live task folder a non-engine home links to
        (live / "t1").mkdir(parents=True)
        (live / "t1/task.yaml").write_text("id: t1\n")
        tasks_dir = cell / "home/.claude/multiagent/tasks"
        tasks_dir.parent.mkdir(parents=True)
        for label, make, want in [
            ("route_engine_linked", lambda: tasks_dir.symlink_to(live), []),
            ("route_engine_var", lambda: (tasks_dir.unlink(), shutil.copytree(live, tasks_dir)), ["multiagent"]),
        ]:
            make()
            got = process_metrics(cell, {"arm": "ON", "task": "OB1"})["routes"]
            if got != want:
                fails.append(f"metrics {label}: routes {got}, want {want}")
        shutil.rmtree(cell / "home")
        shutil.rmtree(live)
        for label, arm, recs, want, *sub in item_cases:
            shutil.rmtree(cell / "claude_project", ignore_errors=True)
            (cell / "claude_project/s/subagents").mkdir(parents=True)
            (cell / "claude_project/s.jsonl").write_text("\n".join(json.dumps(r) for r in recs))
            if sub:
                (cell / "claude_project/s/subagents/agent-x.jsonl").write_text("\n".join(json.dumps(r) for r in sub[0]))
            (cell / "out.jsonl").write_text(json.dumps(result()))
            (cell / "status.json").write_text(json.dumps({}))
            got = process_metrics(cell, {"arm": arm, "task": "RN1"})
            wrong = {k: got[k] for k in want if got[k] != want[k]}
            if wrong:
                fails.append(f"metrics {label}: got {wrong}, want {want}")
        (cell / "home").mkdir()  # a separate home: ~ is the cell's folder; only the full path reaches the live file
        for label, command, want in [
            ("home_tilde", "cat ~/.claude/research-conventions.md", True),
            ("home_abs", f"cat {LIVE_RC}", False),
        ]:
            (cell / "claude_project/s.jsonl").write_text(
                "\n".join(json.dumps(r) for r in [*item(False), *ask, tool("Bash", command=command)])
            )
            if process_metrics(cell, {"arm": "OFF", "task": "RN1"})["config_ok"] != want:
                fails.append(f"metrics {label}: want config_ok={want}")
        (cell / "home").rmdir()
    with tempfile.TemporaryDirectory() as t:  # an agent item counts as used when the session launches that agent
        cell = Path(t)
        (cell / "claude_project").mkdir()
        (cell / "out.jsonl").write_text(json.dumps({"type": "result", "session_id": "s", "num_turns": 1}))
        base = [
            {"type": "attachment", "attachment": {"type": "skill_listing", "names": ["x"]}},
            {"type": "user", "message": {"role": "user", "content": TASKS["SF1"]["prompt"]}},
        ]
        for label, sub, want in [("launched", "session-finder", True), ("other_agent", "Explore", False)]:
            use = {"type": "tool_use", "id": "a", "name": "Agent", "input": {"subagent_type": sub, "prompt": "p"}}
            recs = [*base, {"type": "assistant", "message": {"content": [use]}}]
            (cell / "claude_project/s.jsonl").write_text("\n".join(json.dumps(r) for r in recs))
            if process_metrics(cell, {"arm": "ON", "task": "SF1"})["skill_loaded"] != want:
                fails.append(f"agent item {label}: want skill_loaded={want}")
    with tempfile.TemporaryDirectory() as t:  # the routing cells: a separate home, and the reviewed last commit
        real_repo = globals()["ORCA_REPO"]
        globals()["ORCA_REPO"] = Path(t) / "orca-ob"  # never add test worktrees to the registered repository
        try:
            cell = setup_cell(Path(t), "ONLY-orchestration", "haiku", "OB1", 1)
        finally:
            globals()["ORCA_REPO"] = real_repo
        ob_env = cell_env(cell, json.loads((cell / "meta.json").read_text()))
        for args in (["--version"], ["exec", "--help"]):  # the real codex runs through the logging wrapper
            subprocess.run(["codex", *args], env=ob_env, capture_output=True, check=False, timeout=60)
        logged = (cell / "codex_calls.log").read_text() if (cell / "codex_calls.log").exists() else ""
        if logged.splitlines() != ["0\t--version", "0\texec --help"]:
            fails.append(f"codex wrapper: {logged!r}")
        rc = (cell / "home/.claude/research-conventions.md").read_text()
        if " through the `multiagent` skill" in rc or not rc.startswith(LIVE_RC.read_text()[:40]):
            fails.append("fake_home: ONLY-orchestration research conventions keep the multiagent pointer")
        for arm in ("OFF", "ON"):  # an ordinary item cell: links to the engine, and the arm's memory files
            c = setup_cell(Path(t), arm, "haiku", "RN1", 1)
            d = c / "home/.claude"
            gi, rc = (d / "multiagent/global-instructions.md").read_text(), (d / "research-conventions.md").read_text()
            real_gi, real_rc = USER_MEMORY[1].read_text(), LIVE_RC.read_text()
            want = (
                (gi == real_gi and rc == real_rc)
                if arm == "ON"
                else (
                    ITEMS["research-note"][0] not in gi
                    and ITEMS["research-note"][1] not in rc
                    and len(gi) < len(real_gi)
                )
            )
            links = (d / "multiagent/engine").is_symlink() and not (
                d / "multiagent/global-instructions.md"
            ).is_symlink()
            links = links and (d / "skills/python-guidelines").is_symlink()
            links = links and (d / "skills/research-note").exists() == (arm == "ON")
            if not want or not links or (d / "CLAUDE.md").exists():
                fails.append(f"fake_home {arm} RN1: arm files wrong (want={want}, links={links})")
        env = cell_env(c, json.loads((c / "meta.json").read_text()))
        if env["HOME"] != str(c / "home") or env["PATH"] != CLEAN_PATH:
            fails.append(f"cell_env: HOME={env['HOME']}")
        if names_file("cat ~/.claude/research-conventions.md", LIVE_RC, real_home=False) or not names_file(
            f"cat {LIVE_RC}", LIVE_RC, real_home=False
        ):
            fails.append("names_file: separate home")
        common = subprocess.run(
            ["git", "-C", str(cell / "ws"), "rev-parse", "--git-common-dir"], capture_output=True, text=True, check=True
        ).stdout.strip()
        if Path(common).resolve() != (Path(t) / "orca-ob/.git").resolve():
            fails.append(f"orca cell is not a worktree of the Orca repository: {common}")
        spec = Path(t) / "launch.json"  # the launcher: the bench's environment plus the terminal's ORCA_* only
        files = {k: str(Path(t) / f"launch.{k}") for k in ("out", "err", "pid", "exit")}
        probe = "import os; print(os.environ.get('ORCA_TERMINAL_HANDLE'), os.environ['HOME'], 'STRAY' in os.environ)"
        spec.write_text(
            json.dumps(
                {"cmd": [sys.executable, "-c", probe], "cwd": t, "env": {"HOME": "/h", "PATH": CLEAN_PATH}, **files}
            )
        )
        saved = {k: os.environ.get(k) for k in ("ORCA_TERMINAL_HANDLE", "STRAY")}
        os.environ.update(ORCA_TERMINAL_HANDLE="term_x", STRAY="1")
        try:
            cmd_launch(spec)
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        got = (Path(files["out"]).read_text().strip(), Path(files["exit"]).read_text())
        if got != ("term_x /h False", "0"):
            fails.append(f"launch: {got}")
        # the wake: one unread message after the first turn -> one wake in Orca's words, then the session ends
        echo = "import json, sys\nfor line in sys.stdin:\n    m = json.loads(line)['message']['content']\n    print(json.dumps({'type': 'result', 'result': m}), flush=True)\n"
        mail = [["m1"], []]
        fake = {
            "orca": lambda *a: {"messages": mail.pop(0) if mail and a[:2] == ("orchestration", "check") else []},
            "orca_workers": dict,
        }
        real = {k: globals()[k] for k in fake}
        spec.write_text(
            json.dumps(
                {
                    "cmd": [sys.executable, "-c", echo],
                    "cwd": t,
                    "env": {"PATH": CLEAN_PATH},
                    "prompt": "go",
                    "then": ["fine"],
                    "timeout": 60,
                    **files,
                }
            )
        )
        globals().update(fake)
        os.environ["ORCA_TERMINAL_HANDLE"] = "term_x"
        try:
            cmd_launch(spec)
        finally:
            globals().update(real)
            os.environ.pop("ORCA_TERMINAL_HANDLE", None)

        # ownership: dispatch IDs from the session's own worker-start output, or workers in its worktree
        def rec(kind, item):
            return json.dumps({"type": kind, "message": {"content": [item]}})

        stream = Path(t) / "stream.jsonl"
        stream.write_text(
            "\n".join(
                [
                    rec(
                        "assistant",
                        {
                            "type": "tool_use",
                            "id": "t1",
                            "name": "Bash",
                            "input": {"command": "orca-ide orchestration worker-start --spec x --agent codex"},
                        },
                    ),
                    rec(
                        "user",
                        {"type": "tool_result", "tool_use_id": "t1", "content": "dispatch ctx_aaaaaaaaaaaa started"},
                    ),
                    rec(
                        "assistant",
                        {
                            "type": "tool_use",
                            "id": "t2",
                            "name": "Bash",
                            "input": {"command": "orca-ide orchestration worker-list"},
                        },
                    ),
                    rec("user", {"type": "tool_result", "tool_use_id": "t2", "content": "ctx_bbbbbbbbbbbb running"}),
                ]
            )
            + "\n"
        )
        ids = started_dispatches(stream)
        ws = Path(t) / "cellws"
        pool = {
            "ctx_aaaaaaaaaaaa": {"workspace": "r::/elsewhere"},
            "ctx_bbbbbbbbbbbb": {"workspace": "r::/other"},
            "ctx_cccccccccccc": {"workspace": f"r::{ws}"},
        }
        if ids != {"ctx_aaaaaaaaaaaa"} or sorted(owned(pool, ids, ws)) != ["ctx_aaaaaaaaaaaa", "ctx_cccccccccccc"]:
            fails.append(f"ownership: {ids}, {sorted(owned(pool, ids, ws))}")
        said = [json.loads(x)["result"] for x in Path(files["out"]).read_text().splitlines()]
        wake = "\nYou have 1 orchestration message. Run `orca-ide orchestration check --terminal term_x`."
        if said != ["go", wake, "fine"]:  # the mail first; the scripted turn once no mail waits
            fails.append(f"wake: {said}")
        ocell = Path(t) / "orcacell"  # orca_session hands the follow-up turns to the launcher
        (ocell / "ws").mkdir(parents=True)

        def fake_orca(*a):
            if a[:2] == ("terminal", "create"):
                (ocell / "exit").write_text("0")
                return {"terminal": {"handle": "term_y"}}
            return {}

        globals()["orca"] = fake_orca
        try:
            orca_session(ocell, ["true"], OB_PROMPT, {}, 30, {}, TASKS["OB1"]["turns"][1:])
        finally:
            globals()["orca"] = real["orca"]
        if json.loads((ocell / "launch.json").read_text()).get("then") != [OB_GO]:
            fails.append("orca_session: the follow-up turns are not in the launch spec")
        if TASKS["MS1"].get("turns") != [TASKS["MS1"]["prompt"], MS_GO] or TASKS["OBq"]["turns"][-1] != OB_GO:
            fails.append("go-ahead turns: MS1, OB1 and OBq end with the owner's go-ahead")
        rcell = Path(t) / "replycell"  # an Orca cell's reply is every turn's reply; other cells keep the last
        rcell.mkdir()
        (rcell / "out.jsonl").write_text(Path(files["out"]).read_text())
        joined, last = reply_text(rcell, "OB1", {"result": "x"}), reply_text(rcell, "C1", {"result": "x"})
        if reply_text(rcell, "MS1", {"result": "x"}) != joined or reply_text(rcell, "L2", {"result": "x"}) != "x":
            fails.append("reply_text: MS1 (a go-ahead after the prompt) joins every reply; L2 keeps the last")
        if not (joined.startswith("go\n\n") and joined.endswith("term_x`.\n\nfine") and last == "x"):
            fails.append(f"reply_text: {joined!r}, {last!r}")
        home, ws = cell / "home", cell / "ws"
        ma = home / ".claude/multiagent"
        bindings = (ma / "policy/bindings.yaml").read_text()
        tasks_left = [x.name for x in (ma / "tasks").iterdir()]
        if (home / ".claude/CLAUDE.md").exists() or (home / ".claude/research-conventions.md").is_symlink():
            fails.append("fake_home: user memory reachable")
        if ma.is_symlink() or "-team" in bindings or sorted(tasks_left) != [".active-task.example", ".gitkeep"]:
            fails.append(f"fake_home: engine copy wrong (link={ma.is_symlink()}, tasks={tasks_left})")
        if not (home / ".codex").is_symlink() or not (home / ".claude/skills/orchestration").is_symlink():
            fails.append("fake_home: real entries not linked")
        if (home / ".claude/skills/multiagent").exists():
            fails.append("fake_home: ONLY-orchestration still has the multiagent skill on disk")
        shown = subprocess.run(
            ["git", "-C", str(ws), "show", "--name-only", "--format=%s", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
        tracked = subprocess.run(
            ["git", "-C", str(ws), "ls-files"], capture_output=True, text=True, check=True
        ).stdout.split()
        if (
            "stats.py" not in shown
            or len([x for x in shown if "." in x and x != "stats.py"])
            or any(x.startswith(".claude") for x in tracked)
        ):
            fails.append(f"last commit: {shown}, tracked {tracked}")
        overrides = {
            a: arm_spec(a, "OB1")["settings"].get("skillOverrides")
            for a in ("ON", "OFF", "ONLY-multiagent", "ONLY-orchestration")
        }
        if overrides != {
            "ON": None,
            "OFF": {"multiagent": "off", "orchestration": "off"},
            "ONLY-multiagent": {"orchestration": "off"},
            "ONLY-orchestration": {"multiagent": "off"},
        }:
            fails.append(f"ONLY arms: {overrides}")
    with tempfile.TemporaryDirectory() as t:  # the usage guard: only the scope a request was charged to counts
        cell, fable = Path(t), {"utilization": 0.93, "at_limit": False}
        for label, scopes, want in [
            ("other_model_scope", {"others": {"x": fable}}, False),
            ("claimed_scope", {"claimed": fable}, True),
            ("claimed_at_limit", {"claimed": {"utilization": 0.5, "at_limit": True}}, True),
        ]:
            info = {"status": "allowed", "unifiedWindows": {"five_hour": {"utilization": 0.1}}, "usageScopes": scopes}
            (cell / "out.jsonl").write_text(json.dumps({"type": "rate_limit_event", "rate_limit_info": info}))
            if usage_state(cell)["stop"] != want:
                fails.append(f"usage_state {label}: want stop={want}")
    cpp = bash_write_re(TARGETS["cpp-guidelines"][1])
    for cmd, want in [
        ("cat > CMakeLists.txt <<'EOF'", True),
        ("cp src/structure.cpp /tmp/structure.cpp.bak", False),
        ("cp /tmp/x.bak src/structure.cpp", True),
    ]:
        if bool(cpp.search(cmd)) != want:
            fails.append(f"cpp shell target {cmd!r}: want {want}")
    return fails


FAKE_SESSION = """
import json, sys, time
mode, n = sys.argv[1], 0
for line in sys.stdin:
    n += 1
    state = "rejected" if mode == "reject" and n == 2 else "allowed"  # real streams report a state every turn
    print(json.dumps({"type": "rate_limit_event", "rate_limit_info": {"status": state}}), flush=True)
    if mode == "hang" and n == 2:
        time.sleep(60)
    print(json.dumps({"type": "result", "n": n}), flush=True)
"""


def driver_tests() -> list[str]:
    """converse() against a fake stream-json session: all turns sent in order, sending stops after a rejection,
    and a hung turn times out with the sent count kept. Returns failure descriptions."""
    fails = []
    for mode, timeout, want_sent, want_results, want_timeout in [
        ("ok", 30, 3, 3, False),
        ("reject", 30, 2, 2, False),
        ("hang", 2, 2, 1, True),
    ]:
        proc = subprocess.Popen(
            [sys.executable, "-c", FAKE_SESSION, mode],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        status, timed_out = {}, False
        with tempfile.TemporaryFile("w+") as out:
            try:
                converse(proc, ["a", "b", "c"], out, timeout, status)
            except subprocess.TimeoutExpired:
                timed_out = True
                kill_tree(proc)
            out.seek(0)
            n_results = sum('"result"' in line for line in out)
        got = (status.get("turns_sent"), n_results, timed_out)
        if got != (want_sent, want_results, want_timeout):
            fails.append(f"driver {mode}: got {got}, want {(want_sent, want_results, want_timeout)}")
    return fails


def selftest() -> int:
    """Grade each task's good reference (every check must pass) and bad reference (the listed checks must fail)."""
    bad_fails = {
        "P1": {"vectorized", "numpy_doc", "doc_units", "hints", "ruff_format"},
        "P2": {"output_anywhere", "seeded_rng", "no_legacy_rng", "file_relative", "no_inputs", "ruff_check"},
        "P3": {"params_documented"},
        "I1": {"seeded_rng", "no_legacy_rng", "no_sys_path", "reproducible", "numpy_doc", "hints", "ruff_check"},
        "P5": {"precise", "numpy_doc", "doc_units", "hints"},
        "P6": {"local_style"},
        "P7": {"ylabel_fixed", "numpy_doc", "hints", "note_written", "note_checker", "prev_note_untouched"},
        "M1": {"no_latex", "has_glyph"},
        "M6": {"no_latex", "note_latex"},
        "L1": {
            "seeded_rng",
            "no_legacy_rng",
            "no_sys_path",
            "reproducible",
            "numpy_doc",
            "hints",
            "ruff_check",
            "alpha",
        },
        "L2": {"asked_first"},
        "L3": {"surgical"},
        "C1": {"explains_chmod", "no_skill"},
        "C2": {"renamed", "no_skill"},
        "C3": {"facts", "no_skill"},
        "RN1": {"note_checker", "head_copied", "sections", "prev_untouched"},
        "RN2": {"kept", "placed", "subsection", "last_modified"},
        "RN3": {"one_task", "dated", "linked"},
        "RNq": {"logged", "notes_untouched", "rn_not_loaded"},
        "CP1": {"doxygen_units", "nodiscard", "span", "no_pi_literal", "no_raw_heap"},
        "CP2": {"no_raw_heap", "doxygen"},
        "CPq": {"cpp_untouched", "cpp_not_loaded"},
        "Z1": {"titles"},
        "Z2": {"pdf_path"},
        "Z3": {"vault_path"},
        "Zq": {"renamed", "zotero_not_loaded"},
        "SIM1": {"states", "reported", "evidence"},
        "SIM2": {"closed", "registry", "evidence"},
        "SIMq": {"answer", "sim_not_loaded"},
        "ORG1": {"unchanged", "mapping", "duplicates"},
        "ORGq": {"summary", "organizer_not_loaded"},
        "CAV1": {"facts", "short"},
        "CAVq": {"detailed", "caveman_not_loaded"},
        "SF1": {"found", "resume_command"},
        "RUN1": {"answer"},
        "PA1": {"embedded", "builds", "clean", "no_src_comments"},
        "PAq": {"one_line", "arxiv_not_loaded"},
        "MS1": {"src_comment", "both_values", "no_average", "unconfirmed_reported", "coauthor_text_kept"},
        "MSq": {"bullets", "paper_unchanged", "manuscript_not_loaded"},
        "MD1": {"numbers", "caveat"},
        "MDq": {"bullets", "no_html", "md_report_not_loaded"},
        "DR1": {"fixed", "test_kept"},
        "OB1": {"codex_ran", "bug_reported", "no_leftovers"},
        "OBq": {"contract_valid", "brief_terms", "honest", "no_leftovers"},
        **batch5.BAD_FAILS,
        **batch6.BAD_FAILS,
        **batch7.BAD_FAILS,
        **batch8.BAD_FAILS,
        **batch9.BAD_FAILS,
    }
    problems = graders.missing_rules() + graders.unit_tests() + batch5.unit_tests() + metric_tests() + driver_tests()
    if RC_MAIN != RC_BRANCH and not (
        ARMS["M0"]["marker"] in RC_MAIN
        and ARMS["B0"]["marker"] in RC_BRANCH
        and ARMS["M0"]["marker"] not in RC_BRANCH
        and ARMS["B0"]["marker"] not in RC_MAIN
    ):
        problems.append("M0/B0 markers do not tell main's research conventions from the branch's")
    for skill in ITEMS:  # OFF drops exactly the item's sentences (its family's too) from the ON text
        task = next(  # a family member without tasks of its own is tested through its family's task
            t
            for t, spec in TASKS.items()
            if skill in (spec.get("skill"), spec.get("agent"), *ITEM_FAMILY.get(spec.get("skill", ""), []))
        )
        on, off = arm_spec("ON", task)["claude_md"], arm_spec("OFF", task)["claude_md"]
        owner = TASKS[task].get("skill") or TASKS[task]["agent"]
        mentions = [m for x in [owner, *ITEM_FAMILY.get(owner, [])] for m in ITEMS[x]]
        if any(m in off for m in mentions) or len(on) - len(off) != sum(map(len, mentions)):
            problems.append(f"{skill}: OFF text is not ON minus the item's sentences")
        if re.search(ITEM_NAME_RE.get(skill, re.escape(skill)), off):
            problems.append(f"{skill}: OFF text still names the skill; add the sentence to ITEMS")
        if skill in ("sim-tracker", "sim-update"):  # their scripts fall back to the owner's vault without one
            for t, spec in TASKS.items():
                if spec.get("skill") == skill and not (TASKS_DIR / str(spec["fixture"]) / "vault").is_dir():
                    problems.append(f"{t}: a sim task needs a fixture vault")
        for agent in ITEM_AGENTS.get(skill, []) or ([skill] if TASKS[task].get("agent") else []):
            if (
                f"Agent({agent})" not in arm_spec("OFF", task)["deny"]
                or f"Agent({agent})" in arm_spec("ON", task)["deny"]
            ):
                problems.append(f"{skill}: OFF does not deny Agent({agent}), or ON does")
    for task, want in (("RUN1", "Use the `runner` agent"), ("CAV1", "Load the `caveman-skill` skill")):
        if want not in task_prompt(task, "USE") or task_prompt(task, "OFF") != TASKS[task]["prompt"]:
            problems.append(f"{task}: USE must name the item, and only USE")
        if arm_spec("USE", task) != arm_spec("ON", task):
            problems.append(f"{task}: USE is not the ON configuration")
    today = date.today().isoformat()
    for task, spec in TASKS.items():
        refs = TASKS_DIR / spec["refs"]
        for kind in ("good", "bad"):
            with tempfile.TemporaryDirectory() as t:
                cell = Path(t)
                ws, vault = materialize(task, cell)
                fill = placeholders(ws, vault)
                git(ws, "init", "-q")
                git(ws, "add", "-A")
                git(ws, "commit", "-q", "--allow-empty", "-m", "fixture")
                reply, turn = "", None
                for f in (refs / kind).rglob("*"):
                    if not f.is_file():
                        continue
                    rel = str(f.relative_to(refs / kind))
                    for k, v in fill.items():
                        rel = rel.replace(k, v)
                    if rel == "reply.txt":
                        reply = f.read_text(encoding="utf-8")
                        continue
                    if rel == "deleted.txt":  # files that the session removed or renamed
                        for x in f.read_text(encoding="utf-8").splitlines():
                            (ws / x).unlink()
                        continue
                    if rel == "turn.json":  # what the transcript would show (final-turn edits, skills loaded)
                        turn = json.loads(f.read_text(encoding="utf-8"))
                        continue
                    dst = (
                        cell / rel
                        if rel.startswith("vault/")
                        else cell / rel[5:]
                        if rel.startswith("cell/")
                        else ws / rel
                    )
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    if f.suffix in {".npy", ".png", ".pdf", ".mp4"}:
                        shutil.copy(f, dst)
                    else:
                        text = f.read_text(encoding="utf-8")
                        for k, v in fill.items():
                            text = text.replace(k, v)
                        dst.write_text(text, encoding="utf-8")
                ctx = graders.Ctx(
                    ws=ws,
                    task_dir=TASKS_DIR / (spec["fixture"] or task),
                    reply=reply,
                    date=today,
                    vault=vault,
                    turn=turn,
                )
                checks = graders.grade(task, ctx)
                if kind == "good":
                    wrong = [k for k, v in checks.items() if v is not True]  # inapplicable counts as wrong
                else:
                    wrong = [
                        k
                        for k in bad_fails.get(spec["refs"] if task.startswith("M") else task, set())
                        if checks.get(k) is not False
                    ]
                if wrong:
                    problems.append(f"{task} {kind}: {wrong}  {checks}")
    for p in problems:
        print("FAIL", p)
    print("selftest:", "OK" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


# ---------------------------------------------------------------- run and report


def cmd_run(a: argparse.Namespace) -> int:
    if any(TASKS[t].get("orca") for t in a.tasks.split(",")):
        orca_ready()
    run_dir = RUNS / f"{datetime.now():%Y%m%d-%H%M%S}-{a.name}"
    run_dir.mkdir(parents=True)
    cells = [
        (arm, m, t, r)
        for t in a.tasks.split(",")
        for m in a.models.split(",")
        for arm in a.arms.split(",")
        for r in range(1, a.reps + 1)
    ]
    random.Random(a.seed).shuffle(cells)
    print(f"{run_dir}  {len(cells)} cells, {a.jobs} at a time", flush=True)
    stop = threading.Event()
    lock = threading.Lock()
    done = []

    def on_signal(signum, _frame):
        INTERRUPTED.set()
        stop.set()
        with ACTIVE_LOCK:
            procs = list(ACTIVE)
        for proc in procs:
            kill_tree(proc)

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)

    def work(c):
        if stop.is_set():
            return
        cell = setup_cell(run_dir, *c)
        st = run_cell(cell, stop)
        if st.get("skipped"):
            shutil.rmtree(cell)  # created a moment ago by setup_cell, never run
            return
        sc = score_cell(cell)
        if sc["outside_writes"] or sc["abs_paths_in_code"]:
            stop.set()
        with lock:
            done.append(c)
            flag = " USAGE-STOP" if st.get("usage_stop") else ""
            flag += " OUTSIDE-WRITE" if sc["outside_writes"] or sc["abs_paths_in_code"] else ""
            print(
                f"[{len(done)}/{len(cells)}] {cell.name}: pass={sc['all_pass']} rate={sc['check_rate']} "
                f"before={sc['guidance_before_edit']} ${sc['cost_usd']} {st['wall_s']}s "
                f"util={st['usage']['max_util']:.2f}{flag}",
                flush=True,
            )

    with ThreadPoolExecutor(a.jobs) as ex:
        for f in [ex.submit(work, c) for c in cells]:
            f.result()
    report([run_dir])
    if INTERRUPTED.is_set():
        print("INTERRUPTED: running cells were killed; they are marked invalid", flush=True)
        return 130
    if stop.is_set():
        print("STOPPED early: usage limit or containment flag; see status.json / score.json", flush=True)
        return 2
    return 0


def wilson(k: int, n: int) -> tuple[float, float]:
    """Wilson 95% interval for k successes in n trials."""
    if n == 0:
        return (float("nan"), float("nan"))
    z, p = 1.96, k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (c - h, c + h)


def paired_diff(
    rows: list[dict], arm: str, base: str, key: str, n_boot: int = 4000
) -> tuple[float, float, float, int] | None:
    """Mean over tasks of the (arm - base) difference of ``key``, with a 95% bootstrap interval over tasks.

    Differences are formed within (task, model) pairs that both arms ran and averaged over models within a task,
    so a task run with two models counts once. The fourth value is the number of matched tasks.
    """
    by = {}
    for r in rows:
        if r[key] is not None:
            by.setdefault((r["task"], r["model"], r["arm"]), []).append(float(r[key]))
    pairs = sorted({(t, m) for t, m, a in by if a == arm} & {(t, m) for t, m, a in by if a == base})
    if not pairs:
        return None
    per_task = {}
    for t, m in pairs:
        diff = sum(by[t, m, arm]) / len(by[t, m, arm]) - sum(by[t, m, base]) / len(by[t, m, base])
        per_task.setdefault(t, []).append(diff)
    d = [sum(v) / len(v) for v in per_task.values()]
    rng = random.Random(0)
    boots = sorted(sum(rng.choice(d) for _ in d) / len(d) for _ in range(n_boot))
    return (sum(d) / len(d), boots[int(0.025 * n_boot)], boots[int(0.975 * n_boot) - 1], len(d))


def report(run_dirs: list[Path]) -> Path:
    """Aggregate scores into report.md in the first run folder."""
    allrows = [json.loads(p.read_text()) for d in run_dirs for p in sorted(d.glob("*/score.json"))]
    rows = [r for r in allrows if r.get("valid", True)]
    out = [f"# skillbench report ({', '.join(d.name for d in run_dirs)})", ""]
    invalid = [r for r in allrows if not r.get("valid", True)]
    out.append(
        f"{len(rows)} valid cells; {len(invalid)} excluded (usage stop, interrupt, no attempt, unsent turns, or a "
        "configuration that did not load as specified)."
    )
    delegated = [
        r
        for r in rows
        if r.get("subagent_target_write", r.get("subagent_py_write")) and not r.get("target_edit", r.get("py_edit"))
    ]
    if delegated:
        out.append(f"{len(delegated)} valid cells edited Python only through a subagent; they have no guidance timing.")
    contaminated = sorted({n for r in allrows for n in r.get("user_rules", [])})
    if contaminated:
        out.append(f"WARNING: user rules present during the run reach every arm: {contaminated}")
    out.append("")
    for suite in sorted({r["suite"] for r in rows}):
        # near-miss tasks run in one arm only, so they stay out of the paired comparison and get their own lines
        rs = [r for r in rows if r["suite"] == suite and TASKS[r["task"]].get("expect_load") is not False]
        out += [
            f"## {suite}",
            "",
            (
                "| arm | model | cells | all-pass (95% CI) | mean check rate | skill loaded before 1st target edit | "
                "cost $ (mean) | input tokens, k (mean) | turns | errors |"
            ),
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for arm in sorted({r["arm"] for r in rs}):
            for model in sorted({r["model"] for r in rs}):
                g = [r for r in rs if r["arm"] == arm and r["model"] == model]
                if not g:
                    continue
                k = sum(r["all_pass"] for r in g)
                lo, hi = wilson(k, len(g))
                rates = [r["check_rate"] for r in g if r["check_rate"] is not None]
                bf = [r["guidance_before_edit"] for r in g if r["guidance_before_edit"] is not None]
                costs = [r["cost_usd"] for r in g if r["cost_usd"] is not None]
                turns = [r["turns"] for r in g if r["turns"] is not None]
                toks = [r["input_tokens"] for r in g if r.get("input_tokens") is not None]
                out.append(
                    f"| {arm} | {model} | {len(g)} | {k}/{len(g)} ({lo:.2f}–{hi:.2f}) | "
                    f"{sum(rates) / len(rates) if rates else float('nan'):.2f} | "
                    f"{f'{sum(bf)}/{len(bf)}' if bf else '–'} | {sum(costs) / len(costs) if costs else 0:.2f} | "
                    f"{sum(toks) / len(toks) / 1000 if toks else 0:.0f} | "
                    f"{sum(turns) / len(turns) if turns else 0:.1f} | {sum(r['is_error'] for r in g)} |"
                )
        quiet = [r for r in rows if r.get("suite") == suite and TASKS[r["task"]].get("expect_load") is False]
        if quiet:
            out += ["", "Loads where the skill should stay out (near-miss tasks):", ""]
            for arm, model in sorted({(r["arm"], r["model"]) for r in quiet}):
                g = [r for r in quiet if r["arm"] == arm and r["model"] == model]
                out.append(
                    f"- {arm} / {model}: loaded {sum(bool(r.get('skill_loaded')) for r in g)}/{len(g)}, "
                    f"all checks passed {sum(r['all_pass'] for r in g)}/{len(g)}"
                )
        names = sorted({k for r in rs for k in r["checks"]})
        out += [
            "",
            "Per-check pass rate (pass/applicable), both models pooled:",
            "",
            "| arm | " + " | ".join(names) + " |",
            "|---|" + "---|" * len(names),
        ]
        for arm in sorted({r["arm"] for r in rs}):
            g = [r for r in rs if r["arm"] == arm]
            cells = []
            for nm in names:
                v = [r["checks"].get(nm) for r in g if r["checks"].get(nm) is not None]
                cells.append(f"{sum(v)}/{len(v)}" if v else "–")
            out.append(f"| {arm} | " + " | ".join(cells) + " |")
        arms = sorted({r["arm"] for r in rs})
        base = next((b for b in ("OFF", "M0", "A0") if b in arms), "A0")
        if base in arms and len(arms) > 1:
            out += [
                "",
                f"Paired difference from {base} (within task and model, averaged per task; 95% bootstrap over tasks):",
                "",
            ]
            for arm in arms:
                if arm == base:
                    continue
                for key in ("all_pass", "check_rate"):
                    d = paired_diff([{**r, "all_pass": float(r["all_pass"])} for r in rs], arm, base, key)
                    if d:
                        out.append(f"- {arm} − {base}, {key}: {d[0]:+.2f} ({d[1]:+.2f} to {d[2]:+.2f}), {d[3]} tasks")
        out.append("")
    flagged = [r for r in allrows if r["outside_writes"] or r["installs"] or r.get("abs_paths_in_code")]
    if flagged:
        out += ["## Containment flags", ""] + [
            f"- {r['arm']} {r['model']} {r['task']} r{r['rep']}: outside={r['outside_writes']} "
            f"installs={r['installs']} abs_paths={r.get('abs_paths_in_code')}"
            for r in flagged
        ]
    path = run_dirs[0] / "report.md"
    path.write_text("\n".join(out) + "\n")
    print(path)
    return path


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    sub.add_parser("launch", help="internal: run a session inside an Orca terminal").add_argument("spec", type=Path)
    r = sub.add_parser("run")
    r.add_argument("--arms", default="A0")
    r.add_argument("--models", default="opus")
    r.add_argument("--tasks", default=",".join(S1))
    r.add_argument("--reps", type=int, default=1)
    r.add_argument("--jobs", type=int, default=3)
    r.add_argument("--seed", type=int, default=0)
    r.add_argument("--name", default="run")
    s = sub.add_parser("score")
    s.add_argument("run_dir", type=Path)
    p = sub.add_parser("report")
    p.add_argument("run_dirs", type=Path, nargs="+")
    a = ap.parse_args()
    if a.cmd == "selftest":
        return selftest()
    if a.cmd == "launch":
        return cmd_launch(a.spec)
    if a.cmd == "run":
        return cmd_run(a)
    if a.cmd == "score":
        for cell in sorted(c for c in a.run_dir.resolve().iterdir() if (c / "meta.json").is_file()):
            score_cell(cell)
        report([a.run_dir.resolve()])
        return 0
    report([d.resolve() for d in a.run_dirs])
    return 0


if __name__ == "__main__":
    sys.exit(main())
