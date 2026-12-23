"""Batch 6: does distributing a workload over models pay, and through which route?

One fan-out workload (paper notes to summarize, with remarks to track down) in two sizes, run four ways: OFF (one
plain session), SPLIT (the same, told to split the work over subagents), and ONLY-multiagent / ONLY-orchestration
(told to split it through that skill). Importing this module registers its checks and measures.
"""

from __future__ import annotations

import importlib.util
import json
import re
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
GO = "If you were waiting for my go-ahead: your recommended defaults are fine, so go ahead. If you are done, just say so."
# list prices [USD per million tokens]: input, output, cache read, 5-minute and 1-hour cache write; fitted to the
# costs Claude Code reports, for Orca's workers, whose sessions report none
PRICES = {
    "opus": (4.0, 20.0, 0.2, 5.0, 8.0),
    "fable": (8.0, 40.0, 0.2, 10.0, 16.0),
    "haiku": (0.1, 0.5, 0.01, 0.125, 0.2),
}
LINE = re.compile(
    r"Reproduction:\W*(confirmed|contradicted|unfinished|none)\W*;\s*([^;\n]*);\s*([^\n]*)", re.IGNORECASE
)


def fields(ctx: Ctx, n: int) -> dict[str, float]:
    """Share of pages present, and of right status, person and deviation among the papers where each applies."""
    hit = {k: [] for k in ("pages", "status", "person", "deviation")}
    for name, (status, person, dev) in wl_gen.truth(n).items():
        m = (LINE.findall(after(ctx, f"pages/{name}")) or [None])[-1]
        hit["pages"].append(m is not None)
        got = m or ("", "", "")
        hit["status"].append(got[0].lower() == status)
        if status != "none":
            hit["person"].append(person.lower() in got[1].lower())
        if dev is not None:
            num = re.search(r"\d+(?:\.\d+)?", got[2])
            hit["deviation"].append(bool(num) and float(num[0]) == dev)
    return {k: sum(v) / len(v) for k, v in hit.items()}


def contradicted_listed(ctx: Ctx, n: int) -> bool:
    """overview.md names every contradicted paper and no other."""
    text = after(ctx, "overview.md")
    truth = wl_gen.truth(n)
    return {f for f in truth if f.removesuffix(".md") in text} == {
        f for f, t in truth.items() if t[0] == "contradicted"
    }


def transcript_cost(path: Path) -> tuple[float, str]:
    """List-price cost [USD] and model of a Claude session, from its transcript (each message counted once)."""
    seen = {}
    for line in path.read_text(errors="replace").splitlines():
        if '"usage"' in line:
            try:
                m = json.loads(line).get("message") or {}
            except json.JSONDecodeError:
                continue
            if m.get("id") and m.get("usage"):
                seen[m["id"]] = m
    cost, model = 0.0, ""
    for m in seen.values():
        price = next((p for k, p in PRICES.items() if k in str(m.get("model"))), None)
        if price is None:
            if str(m.get("model")) != "<synthetic>":
                raise ValueError(f"{path.name}: no price for {m.get('model')}")
            continue
        model, u = m["model"], m["usage"]
        split = u.get("cache_creation") or {}
        w1 = split.get("ephemeral_1h_input_tokens", 0)
        w5 = u.get("cache_creation_input_tokens", 0) - w1
        n = (u.get("input_tokens", 0), u.get("output_tokens", 0), u.get("cache_read_input_tokens", 0), w5, w1)
        cost += sum(a * b for a, b in zip(n, price, strict=True)) / 1e6
    return cost, model


def costs(ctx: Ctx) -> dict[str, float]:
    """Cost of a cell by payer: the session with its native subagents, engine workers, Orca's Claude workers [USD],
    and Codex's uncached plus output tokens."""
    cell = ctx.ws.parent
    results = [
        json.loads(x) for x in (cell / "out.jsonl").read_text(errors="replace").splitlines() if '"modelUsage"' in x
    ]
    usage = results[-1]["modelUsage"] if results else {}
    out = {f"usd_{m.split('-')[1]}": round(u["costUSD"], 3) for m, u in usage.items() if m.startswith("claude-")}
    engine = 0.0
    for f in cell.glob("home/.claude/multiagent/tasks/*/events.jsonl"):
        for x in f.read_text().splitlines():
            e = json.loads(x)
            engine += float(e.get("total_cost_usd") or (e.get("data") or {}).get("total_cost_usd") or 0)
    main = results[-1].get("session_id") if results else None
    own = [f for f in cell.glob("claude_project/*.jsonl") if f.stem != main]
    orca = sum(transcript_cost(f)[0] for f in [*own, *cell.glob("orca_workers/*.jsonl")])
    codex = json.loads((cell / "codex_sessions.json").read_text()) if (cell / "codex_sessions.json").is_file() else []
    out |= {"usd_engine": round(engine, 3), "usd_orca": round(orca, 3)}
    out["usd_total"] = round(sum(out.values()), 3)
    out["codex_tokens"] = sum(c.get("fresh", c["tokens"]) for c in codex)
    return out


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
