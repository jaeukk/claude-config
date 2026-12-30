# claude-config

Portable [Claude Code](https://claude.com/claude-code) configuration for **Jaeuk Kim** —
synced across machines via this repo. The checkout *is* `~/.claude`: the home Claude directory is a
working tree of this repository, with secrets and machine-local runtime state gitignored.

## What's tracked

| Path | Purpose |
|---|---|
| `CLAUDE.md` | Always-on global instructions (identity, language, physics coding standards). |
| `settings.json` | Global settings + the `SessionStart` update-check hook. |
| `settings.team.json` | Team-account overlay (`model: opus`); `compose-settings.py` writes `~/.claude-team/settings.json` = composed settings + this layer, as a real file. |
| `skills/` | Skills auto-selected per task, or forced with `/<name>`. |
| `agents/` | Subagents — delegated, persistent-role helpers ("use the X subagent"). |
| `commands/` | Custom slash commands. |
| `hooks/` | Scripts wired into lifecycle events via `settings.json`. |
| `shell/bash_aliases.sh` | Portable interactive Bash functions sourced through `~/.bash_aliases`. |
| `shell/rsync-exclude` | Shared rsync exclude patterns, linked as `~/.rsync-exclude`. |
| `roo-to-claude.md` | Cheatsheet mapping the old Roo Code setup to its Claude Code equivalents. |

Everything else under `~/.claude` (credentials, `sessions/`, `projects/`, caches, and
`settings.local.json` for machine-local overrides) is intentionally **not** tracked — see
[.gitignore](.gitignore).

## Skills

- **`caveman-skill`** — extreme brevity / code-first output.
- **`organizer`** — read and reorganize files in the filesystem.
- **`zotero-obsidian-sync`** — Zotero ↔ Obsidian conventions with per-machine vault-path resolution.
- **`add-task`** — one command that writes a dated task line into the vault's monthly or yearly
  note or a project's `ResearchPlan.md` (place, field order, unique ID, subtasks, a copy in today's
  daily note), also from an email.
- **`manuscript`** — writing and revising LaTeX papers: drafting from the research notes, figures
  and captions, references from Zotero, audits of a draft against the record, replies to
  referees and cover letters.

### Which venue sees which skill

`skills/` is the one source copy for Claude Code, Codex and the Antigravity CLI (`agy`). Each
venue sees only the skills that work there; `scripts/link-skills.sh` holds the two lists and
applies them (symlinks in `~/.codex/skills`, an `include_only` allowlist in
`~/.gemini/config/skills.json`). Run it after adding, renaming or removing a skill. Never copy a
skill into another venue's directory: a copy drifts.

| Skill | Claude Code | Codex | agy |
|---|---|---|---|
| `multiagent` | yes | yes | no (agy is not a conductor host) |
| `add-task` | yes | no (tested in Claude Code only) | no (tested in Claude Code only) |
| every other skill here | yes | yes | yes |
| Orca's `orca-cli`, `orca-computer-use`, `orchestration` (installed in `~/.agents/skills`; this repo tracks only the links) | yes, linked | yes, read there directly | yes |

A skill body is venue-neutral; where tools differ it carries a short venue note (`md-report`
publishing, `research-note` checking, `sim-update` Gmail fallback, Zotero MCP tools).

## Shared global instructions on WSL

The tracked source is `multiagent/global-instructions.md`. It defines folder conventions, language
and where new settings belong. All clients can consult `research-conventions.md` for detailed
procedures. Claude imports both. Restricted workers receive the shared rules in the user brief
and keep their existing system prompt and tool limits. A fresh launch picks up a new revision.

After updating this repository, run `python3 scripts/global-instructions.py check` to list
pending global entry points. `apply` links the Codex, agy and shared entry points and retains
the original files in a local recovery journal. It recognizes the previous two-rule Codex file
and obsolete agy persona by their contents. Resolve an unfamiliar instruction file explicitly.
After an interrupted apply, rerun it or use `rollback`. Reapplying repairs missing links.
Rollback preserves a newly written personal Gemini supplement and archives the original
before-images under `~/.local/state/shared-global-instructions/`. Move a conflicting edited
instruction file aside before retrying. Roll back the entry points before
reverting the repository. This operation leaves the per-client skill lists and credentials alone.

For headless jobs, `python3 scripts/shared-skill.py agy --skill NAME --reference FILE --model MODEL
--prompt TEXT` adds file-specific read rules for a listed skill. For a restricted worker use
`python3 scripts/shared-skill.py produce --skill NAME --reference FILE --brief BRIEF --target-repo REPO
--out DEST --conductor-host codex`. Repeat `--reference` for each needed relative file. The worker
receives a disposable copy of the selected files in its contract read scope.

## Subagents

- **`deep-reasoner`** — the hardest judgment calls (Opus 5.6, maximum effort): returns an analysis and a
  plan, not bulk code.
- **`runner`** — read-only Haiku: gets a small answer out of a long file in a Fable session.
- **`session-finder`** — finds the task, folder and session of earlier work, and the command to resume it.
- **`sim-tracker`** — runs the simulation status poll and relays its report.
- **`cv-publication-updater`** — syncs the CV's publication list with Zotero.
- **`innocore-publication-updater`** — monthly update of the InnoCORE publication spreadsheet.

The vault's own agents (`note`, `paper-reviewer`, `book-summarizer`, `handwritten-notes`,
`owner-question-responder`) are in its `.claude/agents/` and load only there.

## Staying in sync

- **On session start (notify-only):** `hooks/check-config-updates.sh` fetches and warns if the
  local checkout is behind `origin/main`. It never auto-pulls.
- **Updating this machine:** run `update-config`. It refuses a dirty worktree, validates the
  remote Bash fragment before fast-forwarding, composes live settings, and checks the managed
  `~/.bash_aliases` symlink. Machine-specific shell values live outside Git in
  `~/.bash_aliases.local`; start from `shell/bash_aliases.local.example` on a new machine.
  The underlying command remains available by path during bootstrap:
  ```bash
  ~/.claude/scripts/update-config.sh
  ```
- **Pushing changes:** run **`/push-config`** in any Claude Code session to commit the tracked
  config and push to GitHub.

## Notification sound & status line

- **`hooks/notify-sound.sh`** (`Notification` hook) plays an alarm tone whenever Claude Code needs
  your answer or permission. It uses `powershell.exe` beeps on WSL, `afplay` on macOS, and
  `paplay`/`aplay` on Linux, falling back to the terminal bell — so it's a no-op (never errors) on
  a machine with no audio path.
- **`hooks/notify-on-question.sh`** (`Stop` hook) plays the same sound when Claude's *final*
  message asks for a decision or input, and stays silent on purely informational turns — so the
  alarm always means "your input is needed".
- **`hooks/statusline.py`** renders the status line: model, live context-token usage (parsed from
  the session transcript), and session cost.

## Task sessions and upkeep dates

- **`ct <task-id> [focus words]`** (`scripts/task_session.py`, a function in
  `shell/bash_aliases.sh`) starts the Claude session of a vault task. It finds the checkbox line
  that ends with `^<task-id>`, opens the folder that owns it (the code project, otherwise the
  vault; `-p agent|vault|<project>|<label>` chooses another) and names the session
  `project_task-id[_focus]`. `ct -r <task-id>` resumes it; `ct -h` has the details.
- **`scripts/upkeep_stamp.py hangang_touch|backup`** records when the Hangang scratch keep-alive
  and `sync2E` last succeeded, in the vault's `60_Logs/06_Machine/upkeep.json`. Both call it
  themselves; the file holds dates only, so a reader computes the day counts when it is opened.

## Setting up on a new machine

```bash
# Back up an existing ~/.claude if present, then make it this repo's checkout:
cd ~/.claude
git init
git remote add origin git@github.com:jaeukk/claude-config.git   # SSH; or use HTTPS + a credential helper
git fetch origin
git checkout -b main --track origin/main
```

The `.gitignore` ignores everything by default and re-includes only the portable config, so this
won't touch credentials or runtime state already in `~/.claude`. The update hook and `/push-config`
assume the remote can authenticate non-interactively (SSH key or a configured credential helper).
