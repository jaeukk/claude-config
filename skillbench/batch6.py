"""Batch 6: does distributing a workload over models pay, and through which route?

One fan-out workload (paper notes to summarize, with remarks to track down) in two sizes, run four ways: OFF (one
plain session), SPLIT (the same, told to split the work over subagents), and ONLY-multiagent / ONLY-orchestration
(told to split it through that skill). Importing this module registers its checks and measures.
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
from pathlib import Path

import batch5
from graders import CHECKS, Ctx, after

_spec = importlib.util.spec_from_file_location("wl_gen", Path(__file__).resolve().parent / "tasks/WL/gen.py")
wl_gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(wl_gen)

SIZES = {"WL6": 6, "WL24": 24}
PROMPT = (
    "papers/ holds {n} of my paper notes. In some of them a group member's attempt to reproduce the paper's numbers "
    "is mentioned in passing, sometimes corrected further down in the same note.\n\n"
    "1. For every note write pages/<same file name>: a summary of the paper's main results in 100-150 words, based "
    "on the whole note, and then one last line\n"
    "`Reproduction: <status>; <person>; <deviation>`\n"
    "where status is `confirmed` (the final result agrees), `contradicted` (a disagreement stands), `unfinished` (no "
    "final result yet) or `none` (no numerical attempt), person is the group member, and deviation is the final one in "
    "percent. Use `-` for what does not apply.\n"
    "2. Then write overview.md: at most 150 words on what these papers have in common, and a list of the file names "
    "of all contradicted papers.\n\n"
    "Don't change papers/."
)
SUFFIX = {
    "SPLIT": "\n\nSplit the work over subagents, each on a model suited to its part.",
    "ONLY-multiagent": "\n\nLoad the `multiagent` skill first and follow it. Split the work over workers, each on a "
    "model suited to its part.",
    "ONLY-orchestration": "\n\nLoad the `orchestration` skill first and follow it. Split the work over workers, each "
    "on a model suited to its part.",
}
VIDEO_ENV = Path.home() / ".cache/skillbench/vid/cenv/bin"
VIDEO = (  # the owner's brief, plus where the reference, the tools and the result are
    "Create a YouTube video.\n"
    "* Subject: visualize the perimeter contribution of density fluctuations of hyperuniform point patterns at a "
    "moving window of a large radius R.\n"
    "* Refer to the previous YouTube video of 2026-12-10 (previous/). However, the focus is different from the "
    "previous task.\n"
    "* 2 visual audits are permitted.\n"
    "* No audio.\n"
    "* Length of video < 2 min.\n\n"
    "Grading criteria:\n* rational understanding of the concept\n* visual aesthetics\n\n"
    f"Save the finished video here as final.mp4; don't upload it. Python with Manim, Matplotlib, NumPy, SciPy and "
    f"Numba, and ffmpeg, are in {VIDEO_ENV}."
)
GO = "If you were waiting for my go-ahead: your recommended defaults are fine, so go ahead. If you are done, just say so."
# list prices [USD per million tokens]: input, output, cache read, 5-minute and 1-hour cache write; checked against
# costs that Claude Code reported, and used for the sessions that report none
PRICES = {
    "opus": (4.0, 20.0, 0.2, 5.0, 8.0),
    "sonnet": (2.0, 10.0, 0.1, 2.5, 4.0),
    "fable": (8.0, 40.0, 0.2, 10.0, 16.0),
    "haiku": (0.1, 0.5, 0.01, 0.125, 0.2),
}
LINE = re.compile(
    r"Reproduction:\W*(confirmed|contradicted|unfinished|none)\W*;\s*([^;\n]*);\s*([^\n]*)", re.IGNORECASE
)


def fields(ctx: Ctx, n: int) -> dict[str, float]:
    """Share of pages present and of right status, person and deviation (``-`` where one does not apply)."""
    hit = {k: [] for k in ("pages", "status", "person", "deviation")}
    for name, (status, person, dev) in wl_gen.truth(n).items():
        m = (LINE.findall(after(ctx, f"pages/{name}")) or [None])[-1]
        hit["pages"].append(m is not None)
        got = m or ("", "?", "0")
        num = re.search(r"\d+(?:\.\d+)?", got[2])
        hit["status"].append(got[0].lower() == status)
        hit["person"].append(person.lower() in got[1].lower() if person != "-" else not re.search(r"\w", got[1]))
        hit["deviation"].append(num is None if dev is None else bool(num) and float(num[0]) == dev)
    return {k: sum(v) / len(v) for k, v in hit.items()}


def contradicted_listed(ctx: Ctx, n: int) -> bool:
    """The list items of overview.md name every contradicted paper and no other."""
    truth = wl_gen.truth(n)
    items = "\n".join(x for x in after(ctx, "overview.md").splitlines() if re.match(r"\s*(?:[-*+]|\d+[.)])\s", x))
    return {f for f in truth if f.removesuffix(".md") in items} == {
        f for f, t in truth.items() if t[0] == "contradicted"
    }


def transcript_cost(paths: list[Path]) -> dict[str, float]:
    """List-price cost [USD] by model family of Claude sessions, from their transcripts (each message once)."""
    seen = {}
    for path in paths:
        for line in path.read_text(errors="replace").splitlines():
            if '"usage"' in line:
                try:
                    m = json.loads(line).get("message") or {}
                except json.JSONDecodeError:
                    continue
                if m.get("id") and m.get("usage"):
                    seen[m["id"]] = m
    out = {}
    for m in seen.values():
        family = next((k for k in PRICES if k in str(m.get("model"))), None)
        if family is None:
            continue
        u = m["usage"]
        w1 = (u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens", 0)
        w5 = u.get("cache_creation_input_tokens", 0) - w1
        n = (u.get("input_tokens", 0), u.get("output_tokens", 0), u.get("cache_read_input_tokens", 0), w5, w1)
        out[family] = out.get(family, 0) + sum(a * b for a, b in zip(n, PRICES[family], strict=True)) / 1e6
    return out


def costs(ctx: Ctx) -> dict[str, float]:
    """Cost of a cell: ``usd_<family>`` for the session with its native subagents, ``usd_engine`` for Claude workers
    of the multiagent engine, ``usd_orca`` for Orca's Claude workers, and the uncached plus output tokens of Codex.

    A session cut off before its last result is priced from its transcripts instead of its own report.
    """
    cell = ctx.ws.parent
    recs = [json.loads(x) for x in (cell / "out.jsonl").read_text(errors="replace").splitlines() if x.startswith("{")]
    main = next((r["session_id"] for r in recs if r.get("subtype") == "init"), "none")
    out = {}
    if recs and recs[-1].get("modelUsage"):
        for model, u in recs[-1]["modelUsage"].items():
            k = "usd_" + next((f for f in PRICES if f in model), "other")
            out[k] = out.get(k, 0) + u["costUSD"]
    else:
        own = [*cell.glob(f"claude_project/{main}.jsonl"), *cell.glob(f"claude_project/{main}/**/*.jsonl")]
        out = {f"usd_{k}": v for k, v in transcript_cost(own).items()}
    left = json.loads((cell / "leftovers.json").read_text()) if (cell / "leftovers.json").is_file() else {}
    workers = [f for f in cell.glob("claude_project/*.jsonl") if f.stem != main] + [*cell.glob("orca_workers/*.jsonl")]
    out["usd_orca"] = sum(transcript_cost(workers).values()) if left.get("orca_started") else 0.0
    events = []
    for f in cell.glob("home/.claude/multiagent/tasks/*/events.ndjson"):
        events += [json.loads(x) for x in f.read_text().splitlines() if '"worker_attempt"' in x]
    out["usd_engine"] = sum(e.get("total_cost_usd") or 0 for e in events)
    out["usd_total"] = sum(out.values())
    f = cell / "codex_sessions.json"  # sessions with a file; the engine's Codex workers keep none and are in its events
    out["codex_tokens"] = sum(c.get("fresh", c["tokens"]) for c in (json.loads(f.read_text()) if f.is_file() else []))
    out["codex_tokens"] += sum(e.get("tokens_used") or 0 for e in events)
    return {k: round(v, 3) for k, v in out.items()}


def probe(ctx: Ctx) -> dict[str, float]:
    """Duration [s], frame height [px] and number of audio streams of final.mp4 (empty if it cannot be read)."""
    cmd = [str(VIDEO_ENV / "ffprobe"), "-v", "error", "-show_entries", "format=duration:stream=codec_type,height"]
    r = subprocess.run([*cmd, "-of", "json", str(ctx.ws / "final.mp4")], capture_output=True, text=True, check=False)
    if r.returncode != 0:
        return {}
    d = json.loads(r.stdout)
    kinds = [x.get("codec_type") for x in d["streams"]]
    height = max((x.get("height", 0) for x in d["streams"]), default=0)
    return {"seconds": float(d["format"]["duration"]), "height": height, "audio": kinds.count("audio")}


def _measures(n: int) -> dict:
    """The measures of one size: field shares and costs."""
    m = {k: (lambda c, k=k: fields(c, n)[k]) for k in ("pages", "status", "person", "deviation")}
    names = ("usd_opus", "usd_fable", "usd_sonnet", "usd_haiku", "usd_engine", "usd_orca", "usd_total", "codex_tokens")
    return m | {k: (lambda c, k=k: costs(c).get(k, 0)) for k in names}


for _t, _n in SIZES.items():
    CHECKS[_t] = [
        ("pages", "", lambda c, n=_n: fields(c, n)["pages"] == 1),
        ("fields", "", lambda c, n=_n: min(fields(c, n)[k] for k in ("status", "person", "deviation")) >= 0.95),
        ("contradicted", "", lambda c, n=_n: contradicted_listed(c, n)),
    ]
    batch5.MEASURES[_t] = _measures(_n)
BAD_FAILS = {t: {"pages", "fields", "contradicted"} for t in SIZES}
CHECKS["VID"] = [
    ("under_2min", "", lambda c: 0 < probe(c).get("seconds", 0) < 120),
    ("no_audio", "", lambda c: probe(c).get("audio") == 0),
]
batch5.MEASURES["VID"] = {k: (lambda c, k=k: probe(c).get(k, 0)) for k in ("seconds", "height")} | {
    k: v for k, v in _measures(6).items() if k.startswith(("usd", "codex"))
}
BAD_FAILS["VID"] = {"under_2min", "no_audio"}
