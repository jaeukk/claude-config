#!/usr/bin/env python3
"""PostToolUse(Write|Edit|MultiEdit|NotebookEdit|Bash) and PostToolUseFailure(Bash) hook: name the coding guideline a session wrote code without loading.

A session that has already loaded one skill rarely loads the next one by its description, so the first write of
a Python or C++ file is the trigger instead. The reminder is given once per session and skill; it never blocks.
Throwaway files are skipped: ``/tmp``, folders named scratch or scratchpad, and paths with an unexpanded variable.
"""

import json
import re
import sys
import time
from pathlib import Path

SKILLS = {
    "python-guidelines": (".py", ".ipynb"),
    "cpp-guidelines": (".cpp", ".cc", ".cxx", ".hpp", ".hh", ".h"),
}
CODE_PATH = re.compile(r"[^\s'\"|;&<>()=`,:]+\.(?:py|ipynb|cpp|cc|cxx|hpp|hh|h)\b")
SCRATCH = re.compile(r"\$|^/tmp/|/[^/]*scratch(?:pad)?/", re.IGNORECASE)


def written(data: dict) -> list[str]:
    """Absolute paths of the code files a tool call wrote.

    For Bash these are the files that the command names and that changed on disk while it ran: sessions edit
    code with redirects, ``sed -i`` and inline Python alike, so the disk is a better witness than the syntax.
    """
    inp, cwd = data.get("tool_input") or {}, Path(data.get("cwd") or ".")
    if data.get("tool_name") != "Bash":
        path = inp.get("file_path") or inp.get("notebook_path")
        return [str(cwd / path)] if path else []
    since = time.time() - (data.get("duration_ms") or 0) / 1000 - 2
    paths = [cwd / Path(x) for x in CODE_PATH.findall(inp.get("command") or "")]
    return [str(p) for p in paths if p.is_file() and p.stat().st_mtime >= since]


def reminders(paths: list[str], transcript: str) -> list[str]:
    """One sentence per guideline that covers a written file and that the transcript shows neither loaded nor named."""
    out = []
    for skill, suffixes in SKILLS.items():
        path = next((p for p in paths if p.endswith(suffixes)), None)
        if path and not re.search(
            rf'"skill": ?"{skill}"|<command-name>/?{skill}<|has not loaded `{skill}`', transcript
        ):
            out.append(
                f"This session wrote {path} but has not loaded `{skill}`, the owner's standard for that language. "
                "Load it with the Skill tool now, then bring the code you wrote in line with it."
            )
    return out


def main() -> None:
    """Read the hook input on stdin and print the reminders as additionalContext."""
    data = json.load(sys.stdin)
    paths = [p for p in written(data) if not SCRATCH.search(p)]
    if not any(p.endswith(s) for p in paths for ss in SKILLS.values() for s in ss):
        return  # most calls: the transcript is not read
    try:
        transcript = Path(data.get("transcript_path") or "").read_text(encoding="utf-8", errors="replace")
    except OSError:  # no transcript to check: a reminder may repeat, which is harmless
        transcript = ""
    out = reminders(paths, transcript)
    if out:
        event = data.get("hook_event_name") or "PostToolUse"
        print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": "\n".join(out)}}))


if __name__ == "__main__":
    main()
