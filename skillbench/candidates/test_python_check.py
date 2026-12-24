"""Tests for python-check.py: what the hook reports, and that it stays silent on code an edit did not write."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).with_name("python-check.py")
BASE = "import sys\n\n\ndef old(x):\n    y = x\n    return y\n\n\ndef keep(x):\n    return x\n"


def run(tool: str, inp: dict, cwd: str) -> str:
    """Run the hook on one tool call; returns the additionalContext, or '' when silent."""
    env = {**os.environ, "PYTHON_CHECK_ROOTS": cwd}
    r = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps({"tool_name": tool, "tool_input": inp, "cwd": cwd}),
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"] if r.stdout.strip() else ""


class HookTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.f = Path(self.dir) / "m.py"
        self.f.write_text(BASE)

    def edit(self, old: str, new: str) -> str:
        self.f.write_text(self.f.read_text().replace(old, new, 1))
        return run("Edit", {"file_path": str(self.f), "old_string": old, "new_string": new}, self.dir)

    def test_new_function_without_docstring_is_reported(self):
        out = self.edit("def keep(x):", "def added(z):\n    return z\n\n\ndef keep(x):")
        self.assertIn("`added` has no docstring", out)
        self.assertNotIn("`old`", out)

    def test_pytest_function_needs_no_docstring(self):
        self.assertEqual(self.edit("def keep(x):", "def test_keep():\n    assert keep(1) == 1\n\n\ndef keep(x):"), "")

    def test_edit_inside_existing_body_is_silent(self):
        self.assertEqual(self.edit("    y = x\n", "    y = 2 * x\n"), "")

    def test_deletion_is_silent(self):
        self.assertEqual(self.edit("    y = x\n", ""), "")

    def test_sys_path_read_is_silent_and_append_reported(self):
        self.assertEqual(self.edit("    return x\n", "    return sys.path.index(x)\n"), "")
        self.assertIn("sys.path.append", self.edit("    y = x\n", "    sys.path.append(x)\n    y = x\n"))

    def test_syntax_error_is_reported(self):
        out = self.edit("def keep(x):", "def keep(x:")
        self.assertIn("python check of", out)

    def test_old_syntax_error_elsewhere_is_silent(self):
        self.f.write_text(BASE + "\n\ndef broken(:\n    pass\n")
        self.assertEqual(self.edit("    y = x\n", "    y = 3 * x\n"), "")

    def test_sys_path_remove_reported(self):
        self.assertIn("sys.path.remove", self.edit("    y = x\n", "    sys.path.remove(x)\n    y = x\n"))

    def test_shell_heredoc_definition_is_reported_and_read_is_silent(self):
        code = "\n\ndef g(y):\n    return np.random.rand(y)\n"
        self.f.write_text(self.f.read_text() + code)
        out = run("Bash", {"command": f"cat >> m.py <<'EOF'{code}EOF"}, self.dir)
        self.assertIn("`g` has no docstring", out)
        self.assertIn("legacy global RNG", out)
        self.assertEqual(run("Bash", {"command": "cat m.py"}, self.dir), "")

    def test_outside_roots_is_silent(self):
        out = run("Write", {"file_path": str(self.f)}, "/nonexistent-root")
        self.assertEqual(out, "")


if __name__ == "__main__":
    unittest.main()
