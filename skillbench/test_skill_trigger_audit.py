"""Regression test: skill-trigger-audit classifies a load before, after, or without the skill's work."""

import importlib.util
import json
import sqlite3
import sys
import tempfile
import unittest
import unittest.mock
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

spec = importlib.util.spec_from_file_location("sta", Path(__file__).with_name("skill-trigger-audit.py"))
sta = importlib.util.module_from_spec(spec)
sys.modules["sta"] = sta  # dataclass(slots=True) looks its module up here
spec.loader.exec_module(sta)

NOTE = "/v/P/10_ResearchNotes/01_NotConfirmed/2026-12-01.md"


def tool(name, **inp):
    """One assistant line calling ``name`` with ``inp``."""
    return {
        "type": "assistant",
        "timestamp": "2026-12-01T00:00:00Z",
        "cwd": "/v",
        "message": {"content": [{"type": "tool_use", "name": name, "input": inp}]},
    }


class TriggerTest(unittest.TestCase):
    def write(self, lines):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write("\n".join(json.dumps(x) for x in lines) + "\n")
        self.addCleanup(Path(f.name).unlink)
        return f.name

    def test_claude_before_after_never(self):
        s = sta.scan_claude(
            self.write(
                [
                    tool("Skill", skill="research-note"),
                    tool("Edit", file_path=NOTE),
                    tool("Write", file_path="/home/u/10_Projects/x/a.py"),
                    tool("Skill", skill="python-guidelines"),
                    tool("Bash", command="curl -s localhost:23119/api/users/0/items"),
                ]
            )
        )
        self.assertEqual(s.date, "2026-12-01")
        self.assertEqual(
            sta.classify(s, "research-note", s.actions["research-note"][0]),
            ("before", "model"),
        )
        self.assertEqual(
            sta.classify(s, "python-guidelines", s.actions["python-guidelines"][0])[0],
            "after",
        )
        self.assertEqual(
            sta.classify(s, "zotero-obsidian-sync", s.actions["zotero-obsidian-sync"][0])[0],
            "never",
        )
        self.assertNotIn("cpp-guidelines", s.actions)

    def test_rule_load_and_shell_write(self):
        cwd = "/home/u/10_Projects/x"
        rule = {
            "type": "attachment",
            "timestamp": "2026-12-01T00:00:00Z",
            "attachment": {
                "type": "nested_memory",
                "path": "/home/u/.claude/rules/python-core.md",
            },
        }
        s = sta.scan_claude(
            self.write(
                [
                    {**tool("Bash", command="cat fit.py"), "cwd": cwd},
                    rule,
                    {
                        **tool(
                            "Bash",
                            command="cat >> fit.py <<'EOF'\ndef f():\n    pass\nEOF",
                        ),
                        "cwd": cwd,
                    },
                    tool("Bash", command="python3 fit.py > out.txt"),
                    {
                        **tool("Bash", command="echo pass > ../../scratch.py"),
                        "cwd": cwd,
                    },
                ]
            )
        )
        self.assertIn("fit.py", s.actions["python-guidelines"][1])
        outside = sta.scan_claude(self.write([{**tool("Bash", command="echo pass > ../../scratch.py"), "cwd": cwd}]))
        self.assertNotIn("python-guidelines", outside.actions)  # resolves to ~/scratch.py, not a research path
        self.assertEqual(
            sta.classify(s, "python-guidelines", s.actions["python-guidelines"][0]),
            ("before", "rule"),
        )

    def test_user_slash_and_scratch_python_ignored(self):
        s = sta.scan_claude(
            self.write(
                [
                    {
                        "type": "user",
                        "timestamp": "2026-12-01T00:00:00Z",
                        "message": {"content": "<command-name>/research-note</command-name>"},
                    },
                    tool("Edit", file_path=NOTE),
                    tool("Write", file_path="/tmp/x/check.py"),
                ]
            )
        )
        self.assertEqual(
            sta.classify(s, "research-note", s.actions["research-note"][0]),
            ("before", "user"),
        )
        self.assertNotIn("python-guidelines", s.actions)

    def test_codex_relative_patch_and_skill_read(self):
        meta = {
            "type": "session_meta",
            "payload": {
                "source": "cli",
                "cwd": "/v/P",
                "timestamp": "2026-12-01T00:00:00Z",
            },
        }
        read = {
            "type": "response_item",
            "payload": {
                "type": "custom_tool_call",
                "name": "exec",
                "input": 'tools.exec_command({cmd:"sed -n 1,200p ~/.claude/skills/research-note/SKILL.md"})',
            },
        }
        patch = {
            "type": "response_item",
            "payload": {
                "type": "custom_tool_call",
                "name": "exec",
                "input": 'tools.apply_patch("*** Begin Patch\\n*** Update File: 10_ResearchNotes/01_NotConfirmed/2026-12-01.md\\n@@")',
            },
        }
        s = sta.scan_codex(self.write([meta, read, patch]))
        self.assertEqual((s.kind, s.date), ("cli", "2026-12-01"))
        self.assertEqual(
            sta.classify(s, "research-note", s.actions["research-note"][0]),
            ("before", "read"),
        )

    def test_same_work_counts_alike(self):
        """Windows paths, shell reads and writes, failed calls, call order, patches and broken lines."""
        py, cwd = "python-guidelines", "/h/10_Projects/p"

        def timing(*lines, scan=sta.scan_claude):
            s = scan(self.write(lines))
            return sta.classify(s, py, s.actions[py][0]) if py in s.actions else None

        edit = tool("Write", file_path=r"C:\Users\n\10_Projects\p\m.py")
        read = tool("Bash", command="cat ~/.claude/skills/python-guidelines/SKILL.md")
        self.assertEqual(timing(read, edit), ("before", "read"))
        self.assertEqual(timing({"type": "assistant", "message": {"content": [None]}}, [1], edit), ("never", ""))
        skill = tool("Skill", skill=py)
        skill["message"]["content"][0]["id"] = "t1"
        error = {
            "type": "user",
            "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": True}]},
        }
        self.assertEqual(timing(skill, error, edit), ("never", ""))
        both = tool("Write", file_path=cwd + "/m.py")
        both["message"]["content"] += skill["message"]["content"]
        self.assertEqual(timing(both), ("after", "model"))

        def codex(text):
            meta = {"type": "session_meta", "payload": {"source": "cli", "cwd": cwd, "timestamp": "2026-12-01"}}
            call = {"type": "response_item", "payload": {"type": "function_call", "arguments": text}}
            return sta.scan_codex(self.write([meta, call]))

        self.assertIn(py, codex('{"cmd": "echo pass > a.py"}').actions)
        self.assertNotIn(py, codex('{"cmd": "echo pass > a.py", "workdir": "/tmp"}').actions)
        self.assertIn("orca-cli", codex('{"cmd": "orca-ide status"}').actions)
        self.assertEqual(
            codex(json.dumps({"command": ["cat", r"C:\skills\python-guidelines\SKILL.md"]})).loads[0][1], py
        )
        self.assertNotIn(py, codex("*** Begin Patch\n*** Add File: ../../scratch.py\n+x").actions)
        s = codex("*** Begin Patch\n*** Add File: a.py\n+# squeue, see skills/python-guidelines/SKILL.md")
        self.assertEqual((s.loads, list(s.actions)), ([], [py]))
        s = sta.scan_claude(self.write([tool("Bash", command="orca-ide status")]))
        self.assertIn("orca-cli", s.actions)

    def test_no_cases(self):
        with tempfile.TemporaryDirectory() as d, unittest.mock.patch.object(sta, "HOME", Path(d)):
            with (
                unittest.mock.patch.object(sys, "argv", ["x", "--out", d + "/out", "--jobs", "1"]),
                redirect_stdout(StringIO()),
            ):
                sta.main()
            self.assertTrue((Path(d) / "out/cases.csv").read_text().startswith("venue,"))

    def test_agy_blob_calls(self):
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db = f.name
        self.addCleanup(Path(db).unlink)
        con = sqlite3.connect(db)
        con.execute("create table steps (idx integer, step_payload blob)")

        def call(name, args):
            return b"\x12\x09" + name.encode() + b"\x1aZ" + json.dumps(args).encode() + b"\x00"

        con.executemany(
            "insert into steps values (?, ?)",
            [
                (
                    0,
                    call(
                        "view_file",
                        {"AbsolutePath": "/h/.claude/skills/python-guidelines/SKILL.md"},
                    ),
                ),
                (
                    1,
                    call(
                        "write_file",
                        {"Content": "x", "Path": "/h/30_Codes/a.py", "Overwrite": True},
                    ),
                ),
                (
                    2,
                    call(
                        "run_command",
                        {"CommandLine": "curl localhost:23119/api/x", "Cwd": "/h"},
                    ),
                ),
            ],
        )
        con.commit()
        con.close()
        s = sta.scan_agy(db)
        self.assertEqual(
            sta.classify(s, "python-guidelines", s.actions["python-guidelines"][0]),
            ("before", "read"),
        )
        self.assertEqual(
            sta.classify(s, "zotero-obsidian-sync", s.actions["zotero-obsidian-sync"][0])[0],
            "never",
        )


if __name__ == "__main__":
    unittest.main()
