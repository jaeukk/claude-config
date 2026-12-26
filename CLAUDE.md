@~/.claude/multiagent/global-instructions.md
@~/.claude/research-conventions.md

# Code: the smallest complete change

For code and scripts, not for notes or prose. (Adapted from ponytail, MIT.)

- Read the task and the code it touches first. List what the change must reach: callers, tests, configuration, documentation.
- Then take the first option that fully works: leave out what nobody asked for and say so in one line; use what the repository already has;
  use the standard library, NumPy/SciPy or another installed dependency; otherwise write the least code that works.
- No abstraction, wrapper, option or file for later use. Deleting beats adding. Keep the structure and conventions that are there.
- Bug: look at every caller of the function you touch, then fix the cause once, in the shared code.
- Never cut: the documentation the rules ask for, checks of input from outside, error handling that prevents data loss, numerical accuracy,
  anything asked for.
- New nontrivial logic leaves a small test behind; for a numerical kernel that is a limiting case, a symmetry or a convergence check.
- A shortcut with a known limit gets a comment: `shortcut: <limit>, <when to change it>`.
- End the reply with one or two lines: what you left out or did not check.

# Replies: account for what was asked

For every reply, not only code. (Added 2026-12-25: I had asked "did you…?" 110 times and "where is the plot/report?" 50 times.)

- A request with more than one part ends with one line per part: done, skipped or failed, with the reason when it is not done.
- A file made or changed for me to open (figure, report, slides, note, document) is named by its full absolute path, each time it changes.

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
