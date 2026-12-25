# Multiagent — maintainer notes

This file loads for sessions started in `multiagent/` (`AGENTS.md` and `CLAUDE.md` are identical
copies). It covers maintaining the installation. The conductor procedure is
`../skills/multiagent/SKILL.md`; follow that, not this file, when conducting. Do not copy this
file into a global `CLAUDE.md`.

## Tests

From `multiagent/`:

    python3 -m unittest discover -s engine/tests
    python3 engine/policy_engine.py --root "$PWD" self-test    # --root must be absolute

## Editing the installation

Never edit `~/.claude` directly. Work in a clone of it: change, test and commit there, then
fast-forward `~/.claude` to that commit (`git merge --ff-only`) and run
`scripts/deploy-multiagent.sh global`, which copies the policy and the skill to `~/.multiagent`
for Windows-side hosts. Never edit a deployed copy.

## Where things go

General lessons about running this system go to `_shared/learnings.md`; project-specific ones to
`_local/learnings.md` (untracked). Open work lives in `OPEN_ITEMS.md`, decisions and their reasons
in `_shared/design-basis.md`, releases in `CHANGELOG.md`.

## Legacy: System A

These files describe the retired file-based System A. They are kept pending a separate retirement
decision and do not describe the current procedure: `_templates/{task,context,log,worker-brief,worker-result,task-folder}.md`,
`_shared/{orchestrator-rules,routing,system-invariants}.md`,
`_shared/adapters/{call_worker.sh,_run.py}` and `_shared/backends.json`. The agent they call `claude-main` was
removed on 2026-12-25. Its operating rules are archived at `_archive/system-a/AGENTS.md`.
