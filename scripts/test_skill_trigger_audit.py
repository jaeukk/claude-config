"""Regression test: skill-trigger-audit classifies a load before, after, or without the skill's work."""

import importlib.util
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "sta", Path(__file__).with_name("skill-trigger-audit.py")
)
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
            sta.classify(
                s, "zotero-obsidian-sync", s.actions["zotero-obsidian-sync"][0]
            )[0],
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
        self.assertEqual(s.actions["python-guidelines"][0], 2)
        outside = sta.scan_claude(
            self.write(
                [{**tool("Bash", command="echo pass > ../../scratch.py"), "cwd": cwd}]
            )
        )
        self.assertNotIn(
            "python-guidelines", outside.actions
        )  # resolves to ~/scratch.py, not a research path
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
                        "message": {
                            "content": "<command-name>/research-note</command-name>"
                        },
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

    def test_agy_blob_calls(self):
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db = f.name
        self.addCleanup(Path(db).unlink)
        con = sqlite3.connect(db)
        con.execute("create table steps (idx integer, step_payload blob)")

        def call(name, args):
            return (
                b"\x12\x09"
                + name.encode()
                + b"\x1aZ"
                + json.dumps(args).encode()
                + b"\x00"
            )

        con.executemany(
            "insert into steps values (?, ?)",
            [
                (
                    0,
                    call(
                        "view_file",
                        {
                            "AbsolutePath": "/h/.claude/skills/python-guidelines/SKILL.md"
                        },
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
            sta.classify(
                s, "zotero-obsidian-sync", s.actions["zotero-obsidian-sync"][0]
            )[0],
            "never",
        )


if __name__ == "__main__":
    unittest.main()
