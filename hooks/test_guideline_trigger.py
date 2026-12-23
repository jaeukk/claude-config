"""Tests of guideline-trigger.py: which writes trigger a reminder, and that it is given once."""

import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location("trigger", Path(__file__).with_name("guideline-trigger.py"))
trigger = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(trigger)


def call(tool: str, transcript: str = "", **inp: str) -> list[str]:
    """Reminders for one tool call made in /home/u/proj."""
    return trigger.reminders({"tool_name": tool, "tool_input": inp, "cwd": "/home/u/proj"}, transcript)


@pytest.mark.parametrize(
    ("tool", "inp", "skill"),
    [
        ("Write", {"file_path": "/home/u/proj/a.py"}, "python-guidelines"),
        ("Edit", {"file_path": "/home/u/proj/src/a.hpp"}, "cpp-guidelines"),
        ("Bash", {"command": "cat > run/a.py <<'E'\nx=1\nE"}, "python-guidelines"),
        ("Bash", {"command": "cat <<'E' | tee 'my dir/a.cpp'\nint x;\nE"}, "cpp-guidelines"),
    ],
)
def test_reminds(tool: str, inp: dict, skill: str) -> None:
    """A code file in the project gives one reminder that names its skill."""
    out = call(tool, **inp)
    assert len(out) == 1 and f"`{skill}`" in out[0]


@pytest.mark.parametrize(
    ("tool", "inp"),
    [
        ("Write", {"file_path": "/home/u/proj/a.md"}),
        ("Write", {"file_path": "/tmp/x/a.py"}),
        ("Write", {"file_path": "/home/u/proj/90_Scratch/a.py"}),
        ("Bash", {"command": "cat > $S/a.py <<'E'\nE"}),
        ("Bash", {"command": "python3 a.py > out.txt"}),
        ("Bash", {"command": "grep -n x a.py"}),
    ],
)
def test_silent(tool: str, inp: dict) -> None:
    """Other files, throwaway code and reads give none."""
    assert call(tool, **inp) == []


def test_once() -> None:
    """A loaded skill, a typed one, or an earlier reminder silences it; another skill does not."""
    f = {"file_path": "/home/u/proj/a.py"}
    assert call("Write", '"name":"Skill","input":{"skill":"python-guidelines"}', **f) == []
    assert call("Write", "<command-name>/python-guidelines</command-name>", **f) == []
    assert call("Write", call("Write", **f)[0], **f) == []
    assert len(call("Write", '"input":{"skill":"caveman-skill"}', **f)) == 1
