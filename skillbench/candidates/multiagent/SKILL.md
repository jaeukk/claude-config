---
name: multiagent
description: Conductor mode for Claude Code or Codex. One session does the work; this skill adds independent review by the other model family, in rounds that end, for consequential work or work without a test oracle, plus team-account routing and contained writes or publication with a record. Use when invoked as /multiagent, when the user asks for multiagent conductor mode, a cross-vendor review or audit cycles ("review with codex", "up to three audit rounds"), or when Claude and Codex should collaborate without recursively spawning conductors. Supervising Orca workers is Orca's `orchestration` skill, not this one.
---

# Multiagent

**You do the work: production, fixes and synthesis stay in this session.** Splitting work over workers has saved time on many
small independent items and has never improved a result in tests, while it cost more. Split only when the user asks for it, for the
team account, or for about ten or more items that don't depend on each other (`references/engine.md`, "Accounts").

What other agents are for is **review**: a reader who doesn't share your assumptions. The rest of this page is how to run it.

## 1. Settle the terms once

Four things, from the request and the project's own documents; ask the user once for what they leave open, with a default for each:
what the work must withstand; what blocks (a realistic trigger plus its impact; everything else goes on a list of open items); how many
rounds; when to stop.

## 2. Write the claims down

List every claim the artifact must satisfy, one per line and numbered, in a file outside the deliverables: each promise of its specification,
documentation, docstrings and messages; for code, also each file or state it touches with everyone else who touches it, and each
way out of each operation; for a derivation or a text, each number, limit, sign, assumption and source. This list is the measure of coverage for you and for
every reviewer. A review without it stops at the first few findings, and the rest come out one round at a time.

## 3. Break it yourself first

Go through the list and try to make each claim fail **by running something**: the program with that input, that interruption, that
second process; the formula in a limiting case or against a direct numerical calculation. Reading isn't a check. Fix what fails (step 6). A reviewer's
round is for what you can't see, not for what you haven't looked at.

## 4. The review round

Round 1 has **two independent reviewers at the same time with the same brief**: the other family, through the engine, and one subagent
of your own with a fresh context (`general-purpose`, told to change nothing in the artifact and to work in a copy).

    cd ~/.claude/multiagent && python3 engine/policy_engine.py review --conductor-host claude-code \
        --target-repo <abs> --brief <file> --out <findings.md> --review-copy

`--review-copy` lets the Codex reviewer run things in a throwaway copy; leave it out when there is nothing to run. (A Codex conductor passes
`--conductor-host codex` without `--review-copy`: its reviewer is a Claude that can only read, so the conductor runs the reproductions.) The call takes minutes: start it in the background, wait for it, and never end your turn while it runs. If the reviewer is
refused, read `references/authorship.md`.

The brief holds:

- the terms of step 1 and the numbered claims;
- from round 2 on: what was found, how each finding was settled, and the diff since the last round;
- "Return **every** blocking finding, not the first few. For each: place, trigger, the command or calculation that shows it, what comes
  out, and what should.";
- "End with one line per claim: `holds` (and what you ran), `fails`, or `not checked`."

## 5. Triage

Reproduce each finding yourself before you touch anything. Shown and blocking: fix. Shown, not blocking: open items. Not shown: reject, with
the reason in the next brief, so that it doesn't come back.

Compare the two lists of round 1. If most findings are on one list only, much is still unseen by both: round 2 again covers the whole
artifact, with the same two reviewers.

## 6. Fix the cause

- Look for the same mistake in the whole artifact and fix all of its places together.
- Prefer removing the mechanism that fails to guarding it. A second finding in the same mechanism means: simplify it now.
- Turn the reproduction into a test that fails before the fix and passes after it.
- Run all tests and the reproductions of all earlier rounds: a fix often breaks its neighbor.

## 7. The next round, or stop

Otherwise a later round has one reviewer and covers the last fixes with everything they touch, and the claims that are still `not checked` or were only read. What
was verified by running and has not changed since is not reviewed again.

Stop when a round leaves no blocking finding and no unchecked claim, or when the rounds are used up. If all blocking findings of a round
are in code written since the round before, simplify that code and give it one more round, if there is one left, then stop. The agreed number of rounds is never exceeded, and an unspent round is not a reason to run it.

Report: rounds run, defects fixed per round, what was rejected and why, open items, and which claims nobody could check.

## Routes and references

- `references/engine.md`: contracts, leases and several roles on one contract; model tiers and bindings; the two Claude logins (team must **never** use Fable), handing a
  self-contained job to the team account with `produce`; cost records; approvals and what the hook enforces. Read it before any use of the
  engine other than the `review` call above.
- `references/workers.md`: `--out`, `--write` and `--exec`, the headless team driver. Read it before you dispatch a worker that writes.
- `references/authorship.md`: how a reviewer is cleared against the authors.
- `references/hosts.md`: Claude Code and Codex limits, and what a reviewer can execute.
