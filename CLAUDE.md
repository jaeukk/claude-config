@~/.claude/multiagent/global-instructions.md
@~/.claude/research-conventions.md

# Ponytail precedence

The `ponytail` plugin injects an always-on "laziest solution that works" ladder
(YAGNI → reuse → stdlib → native → installed dep → one line → minimum). Where it
meets the rules above:

- **Documentation is not boilerplate.** The Doxygen comment per C++ function required
  above — and the NumPy-style docstrings the `python-guidelines` skill requires — are
  explicitly requested, so they fall under ponytail's own "never simplify away
  anything explicitly requested."
- **Scope is code.** Ponytail does not govern Obsidian research notes, manuscripts,
  literature summaries, or Korean prose.
- **Ambiguity still gets a question.** Ponytail's "never stall, ship the lazy
  version" governs *solution scope*; genuine *requirement* ambiguity — two readings
  leading to materially different work — still gets asked about first.
- **`/ponytail-review` vs `/simplify`.** ponytail-review reports an over-engineering
  delete-list and changes nothing; `/simplify` applies fixes. Neither replaces
  `/code-review`, which hunts bugs.

# "audit N rounds"

When I type "audit N rounds", with or without a target, Codex reviews and you fix, for at most N rounds. The target is what I name, or else
what this session last changed. Don't ask me for the terms: N is the budget and the brief below holds the defaults, which replaces the
question round of "Review and audit discipline"; the rest of that section still applies. Say in one line what you audit, then start.
If Codex wrote the target, a fresh Claude subagent reviews it instead: copy the folder to the scratchpad, give it the copy and the same brief, and say so.

1. Write the brief from `~/.claude/multiagent/audit-prompt.md`, with every `<...>` filled in for this target.
2. Run it in the background and wait for it (`--target-repo` is the smallest folder that holds the target and its tests; brief and
   findings go inside it, and you remove them at the end; give real paths from `realpath`, in quotes, since a path through a link such as
   `~/20_Notes` is refused):
   `cd ~/.claude/multiagent && python3 engine/policy_engine.py review --conductor-host claude-code --target-repo "<abs>" --brief "<abs>" --out "<abs>" --review-copy`
3. Reproduce each finding before you touch anything. Fix the real ones at their cause with the smallest change that does it, reject the others with a reason.
4. Run the tests, and the version from before the round and the present one on the same ordinary inputs: put back what a fix broke.
5. Next round: the brief's part for later rounds. Stop before N when a round finds nothing that counts, or only faults in the last fixes.
6. Report the rounds run, what was fixed in each, what was rejected and why, and what stays open. Commit only if I ask.
