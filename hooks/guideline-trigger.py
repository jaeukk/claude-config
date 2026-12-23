#!/usr/bin/env python3
"""PostToolUse(Write|Edit|MultiEdit|Bash) hook: name the coding guideline a session wrote code without loading.

A session that has already loaded one skill rarely loads the next one by its description, so the first write of
a Python or C++ file is the trigger instead. The reminder is given once per session and skill; it never blocks.
Throwaway files are skipped: ``/tmp``, folders named scratch or scratchpad, and paths with an unexpanded variable.
"""

import json
import re
import sys
from pathlib import Path

SKILLS = {
    "python-guidelines": (".py", ".ipynb"),
    "cpp-guidelines": (".cpp", ".cc", ".cxx", ".hpp", ".hh", ".h"),
}
BASH_TARGET = re.compile(
    r"(?:>>?|\btee\b(?:\s+-a)?)\s*(['\"]?)([^'\"|;&<>()\n]+?\.(?:py|ipynb|cpp|cc|cxx|hpp|hh|h))\1(?=[\s;|&)]|$)"
)
SCRATCH = re.compile(r"\$|^/tmp/|/[^/]*scratch(?:pad)?/", re.IGNORECASE)


def written(data: dict) -> list[str]:
    """Absolute paths of the files a tool call wrote (for Bash, the targets of redirects and tee)."""
    inp = data.get("tool_input") or {}
    if data.get("tool_name") == "Bash":
        paths = [m.group(2).strip() for m in BASH_TARGET.finditer(inp.get("command") or "")]
    else:
        paths = [inp.get("file_path") or ""]
    return [str(Path(data.get("cwd") or ".") / Path(p).expanduser()) for p in paths if p]


def reminders(data: dict, transcript: str) -> list[str]:
    """One sentence per guideline that covers a written file and that the transcript shows neither loaded nor named."""
    out = []
    for skill, suffixes in SKILLS.items():
        path = next((p for p in written(data) if p.endswith(suffixes) and not SCRATCH.search(p)), None)
        loaded = re.search(rf'"skill": ?"{skill}"|<command-name>/?{skill}<|has not loaded `{skill}`', transcript)
        if path and not loaded:
            out.append(
                f"This session wrote {path} but has not loaded `{skill}`, the owner's standard for that language. "
                "Load it with the Skill tool now, then bring the code you wrote in line with it."
            )
    return out


def main() -> None:
    """Read the hook input on stdin and print the reminders as additionalContext."""
    data = json.load(sys.stdin)
    try:
        transcript = Path(data.get("transcript_path") or "").read_text(encoding="utf-8", errors="replace")
    except OSError:  # no transcript to check: a reminder may repeat, which is harmless
        transcript = ""
    out = reminders(data, transcript)
    if out:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "\n".join(out)}}))


if __name__ == "__main__":
    main()
