"""Tests of guideline-trigger.py: which writes trigger a reminder, and that it is given once."""

import importlib.util
import os
import re
import time
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location("trigger", Path(__file__).with_name("guideline-trigger.py"))
trigger = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(trigger)


@pytest.fixture
def proj(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project with a file just written (new.py, new.hpp) and an old one (old.py), not counted as /tmp."""
    monkeypatch.setattr(trigger, "SCRATCH", re.compile(r"\$|/[^/]*scratch(?:pad)?/", re.IGNORECASE))
    (tmp_path / "90_Scratch").mkdir()
    for name in ("new.py", "new.hpp", "old.py", "90_Scratch/new.py"):
        (tmp_path / name).write_text("x = 1\n")
    os.utime(tmp_path / "old.py", (time.time() - 3600,) * 2)
    return tmp_path


def call(cwd: Path, tool: str, transcript: str = "", **inp: str) -> list[str]:
    """Reminders for one tool call that took 0.1 s."""
    data = {"tool_name": tool, "tool_input": inp, "cwd": str(cwd), "duration_ms": 100}
    return trigger.reminders([p for p in trigger.written(data) if not trigger.SCRATCH.search(p)], transcript)


@pytest.mark.parametrize(
    ("tool", "inp", "skill"),
    [
        ("Write", {"file_path": "/home/u/proj/a.py"}, "python-guidelines"),
        ("Edit", {"file_path": "/home/u/proj/src/a.hpp"}, "cpp-guidelines"),
        ("NotebookEdit", {"notebook_path": "/home/u/proj/a.ipynb"}, "python-guidelines"),
        ("Bash", {"command": "cat > new.py <<'E'\nx=1\nE"}, "python-guidelines"),
        ("Bash", {"command": "python3 - <<'E'\np='new.hpp'\nopen(p,'w').write(s)\nE"}, "cpp-guidelines"),
        ("Bash", {"command": "sed -i 's/1/2/' new.py old.py"}, "python-guidelines"),
    ],
)
def test_reminds(proj: Path, tool: str, inp: dict, skill: str) -> None:
    """A code file written in the project gives one reminder that names its skill."""
    out = call(proj, tool, **inp)
    assert len(out) == 1 and f"`{skill}`" in out[0]


@pytest.mark.parametrize(
    ("tool", "inp"),
    [
        ("Write", {"file_path": "/home/u/proj/a.md"}),
        ("Write", {"file_path": "/home/u/proj/90_Scratch/a.py"}),
        ("Bash", {"command": "cat > 90_Scratch/new.py <<'E'\nE"}),
        ("Bash", {"command": "cat > $S/new.py <<'E'\nE"}),
        ("Bash", {"command": "python3 old.py > out.txt"}),
        ("Bash", {"command": "ls"}),
    ],
)
def test_silent(proj: Path, tool: str, inp: dict) -> None:
    """Other files, throwaway code and reads give none."""
    assert call(proj, tool, **inp) == []


def test_tmp_is_throwaway() -> None:
    """A file under /tmp gives none."""
    assert call(Path("/home/u"), "Write", file_path="/tmp/x/a.py") == []


def test_once(proj: Path) -> None:
    """A loaded skill, a typed one, or an earlier reminder silences it; another skill does not."""
    f = {"file_path": "/home/u/proj/a.py"}
    assert call(proj, "Write", '"name":"Skill","input":{"skill":"python-guidelines"}', **f) == []
    assert call(proj, "Write", "<command-name>/python-guidelines</command-name>", **f) == []
    assert call(proj, "Write", call(proj, "Write", **f)[0], **f) == []
    assert len(call(proj, "Write", '"input":{"skill":"caveman-skill"}', **f)) == 1
