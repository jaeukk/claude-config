#!/usr/bin/env bash
# Deploy the canonical multiagent package (~/.claude/multiagent) to a consumer.
#
#   deploy-multiagent.sh global
#       Refresh the global fallback home (~/.multiagent on this machine):
#       policy/ + skills/multiagent, plus a provenance stamp. A live global
#       deploy verifies the committed headers and refreshes native vault agents.
#       Supplying a separate destination stages the fallback only.
#       Codex does not read this skill copy: since 2026-09-29 ~/.codex/skills/multiagent
#       links to the canonical ~/.claude/skills/multiagent, so skill edits reach Codex
#       without a deploy. The policy/ fallback here is still what a deploy refreshes.
#
#   deploy-multiagent.sh project <dir>
#       Install/refresh a project installation at <dir>/_multiagent:
#       full package, but existing tasks/ and _local/ contents are preserved.
#
# Deployed copies are consumers — edit ~/.claude/multiagent in the config repo
# and re-run this script; never edit a deployed copy in place.
set -euo pipefail

CLAUDE_DIR="${CLAUDE_DIR:-$HOME/.claude}"
SRC="$CLAUDE_DIR/multiagent"
[ -d "$SRC" ] || { echo "ERROR: canonical package not found at $SRC" >&2; exit 1; }

SOURCE_COMMIT=$(git -C "$CLAUDE_DIR" rev-parse HEAD) ||
  { echo "ERROR: $CLAUDE_DIR is not a Git worktree" >&2; exit 1; }
sources=(multiagent skills/multiagent scripts/deploy-multiagent.sh scripts/sync-agent-models.py)
if [[ "${1:-}" == global && -z "${2:-}" ]]; then
  sources+=(agents)
fi
SOURCE_STATUS=$(git -C "$CLAUDE_DIR" status --porcelain --untracked-files=all -- "${sources[@]}")
if [[ -n "$SOURCE_STATUS" && "${MULTIAGENT_ALLOW_DIRTY:-0}" != 1 ]]; then
  echo "ERROR: deployment sources are dirty; commit/stash them or set MULTIAGENT_ALLOW_DIRTY=1" >&2
  exit 1
fi
SOURCE_DIRTY=$([[ -n "$SOURCE_STATUS" ]] && printf true || printf false)
SOURCE_REPOSITORY=$(git -C "$CLAUDE_DIR" remote get-url origin 2>/dev/null || printf unknown)

stamp() {  # stamp <target-dir>
  {
    echo "deployed-from: $SRC"
    echo "source-repository: $SOURCE_REPOSITORY"
    echo "source-commit: $SOURCE_COMMIT"
    echo "source-dirty: $SOURCE_DIRTY"
    echo "deployment-mode: $MODE"
    echo "reproducible: $([[ "$SOURCE_DIRTY" == false ]] && printf true || printf false)"
    echo "deployed-at: $(date +%F)"
    echo "rule: do not edit here — edit the config repo and re-run scripts/deploy-multiagent.sh"
  } > "$1/.deployed-from"
}

MODE="${1:-}"
case "$MODE" in
  global)
    DST="${2:-$HOME/.multiagent}"
    # Staging to another folder must not touch either live agent tree.
    if [[ -z "${2:-}" ]]; then
      sync_agents="$CLAUDE_DIR/scripts/sync-agent-models.py"
      if ! python3 "$sync_agents" --check "$CLAUDE_DIR/agents"; then
        echo "Run 'python3 scripts/sync-agent-models.py agents' in the configuration clone and publish the generated headers with the policy." >&2
        exit 1
      fi
      if vault=$(python3 "$CLAUDE_DIR/skills/research-note/scripts/find_root.py" --vault); then
        if [[ -d "$vault/.claude/agents" ]]; then
          python3 "$sync_agents" "$vault/.claude/agents"
        fi
      else
        echo "No unique vault found. Skipping native vault agent sync." >&2
      fi
    fi
    mkdir -p "$DST/skills"
    rm -rf "$DST/policy" "$DST/skills/multiagent" "$DST/skills/orchestration"  # last: pre-rename copy
    cp -r "$SRC/policy" "$DST/policy"
    cp -r "$CLAUDE_DIR/skills/multiagent" "$DST/skills/multiagent"
    stamp "$DST"
    echo "global deployment refreshed: $DST"
    ;;
  project)
    [ -n "${2:-}" ] || { echo "usage: deploy-multiagent.sh project <dir>" >&2; exit 1; }
    DST="$2/_multiagent"
    mkdir -p "$DST"
    rsync -a --delete \
      --exclude='tasks/*' --exclude='_local/*' \
      --exclude='.ruff_cache' --exclude='__pycache__' --exclude='*.pyc' \
      --exclude='.deployed-from' \
      "$SRC/" "$DST/"
    mkdir -p "$DST/tasks" "$DST/_local"
    touch "$DST/tasks/.gitkeep" "$DST/_local/.gitkeep"
    stamp "$DST"
    echo "project deployment refreshed: $DST"
    ;;
  *)
    echo "usage: deploy-multiagent.sh global [dst] | project <dir>" >&2
    exit 1
    ;;
esac
