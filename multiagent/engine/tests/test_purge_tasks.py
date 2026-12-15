"""Tests for ``purge-tasks``: which task folders qualify, and that only those are deleted."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ENGINE = Path(__file__).resolve().parents[1]
ROOT = ENGINE.parent
sys.path.insert(0, str(ENGINE))

import policy_engine as pe  # noqa: E402

DAY = 86400


def make_task(tasks: Path, name: str, status: str = "complete", idle_days: float = 90,
              task_id: str | None = None) -> Path:
    """Create a task folder with a contract and one worker file, all last modified
    ``idle_days`` days ago."""
    folder = tasks / name
    (folder / "workers" / "critic").mkdir(parents=True)
    (folder / "workers" / "critic" / "result.md").write_text("findings\n", encoding="utf-8")
    (folder / "task.yaml").write_text(
        json.dumps({"task_id": task_id or name, "status": status}), encoding="utf-8")
    age(folder, idle_days)
    return folder


def age(folder: Path, idle_days: float) -> None:
    """Set the modification time of a folder and everything in it to ``idle_days`` days ago."""
    stamp = time.time() - idle_days * DAY
    for parent, folders, files in os.walk(folder):
        for name in folders + files:
            os.utime(Path(parent) / name, (stamp, stamp), follow_symlinks=False)
    os.utime(folder, (stamp, stamp))


class PurgeTasksTest(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name).resolve()
        self.tasks = self.base / "tasks"
        self.tasks.mkdir()

    def names(self, report: dict) -> list[str]:
        return [Path(row["task"]).name for row in report["eligible"]]

    def test_default_lists_and_deletes_nothing(self) -> None:
        old = make_task(self.tasks, "old-complete")
        report = pe.purge_tasks([self.tasks])
        self.assertEqual(self.names(report), ["old-complete"])
        self.assertNotIn("deleted", report["eligible"][0])
        self.assertTrue((old / "workers" / "critic" / "result.md").is_file())

    def test_delete_removes_only_finished_idle_tasks(self) -> None:
        make_task(self.tasks, "old-complete")
        make_task(self.tasks, "old-failed", status="failed")
        make_task(self.tasks, "old-cancelled", status="cancelled")
        kept = [
            make_task(self.tasks, "old-pending", status="pending"),
            make_task(self.tasks, "old-blocked", status="blocked"),
            make_task(self.tasks, "old-active", status="active"),
            make_task(self.tasks, "old-done", status="done"),  # not an engine status
            make_task(self.tasks, "recent-complete", idle_days=59),
            make_task(self.tasks, "pointed-at"),
            make_task(self.tasks, "leased"),
            make_task(self.tasks, "other-id", task_id="something-else"),
            make_task(self.tasks, "Not_A_Task_ID"),
        ]
        (self.tasks / ".active-task").write_text("pointed-at\n", encoding="utf-8")
        (self.tasks / "leased" / "lease.json").write_text("{}", encoding="utf-8")
        age(self.tasks / "leased", 90)
        bare = self.tasks / "no-contract"
        bare.mkdir()
        (bare / "notes.md").write_text("x", encoding="utf-8")
        age(bare, 90)
        yaml_task = make_task(self.tasks, "real-yaml")
        (yaml_task / "task.yaml").write_text("task_id: real-yaml\nstatus: complete  # hand-written\n",
                                             encoding="utf-8")
        age(yaml_task, 90)
        kept += [bare, yaml_task]

        report = pe.purge_tasks([self.tasks], delete=True)

        self.assertEqual(self.names(report), ["old-cancelled", "old-complete", "old-failed"])
        self.assertTrue(all(row["deleted"] for row in report["eligible"]))
        self.assertEqual(report["errors"], [])
        for name in ("old-complete", "old-failed", "old-cancelled"):
            self.assertFalse((self.tasks / name).exists(), name)
        for folder in kept:
            self.assertTrue(folder.is_dir(), folder.name)
            self.assertTrue(any(folder.iterdir()), folder.name)
        self.assertEqual(sum(report["kept"].values()), len(kept))
        self.assertEqual(report["kept"]["idle under 60 days"], 1)

    def test_a_recent_file_anywhere_keeps_the_task(self) -> None:
        folder = make_task(self.tasks, "touched")
        fresh = folder / "workers" / "critic" / "result.md"
        fresh.write_text("new", encoding="utf-8")  # rewritten now; every folder's own time stays old
        self.assertLess((folder / "workers" / "critic").stat().st_mtime, time.time() - 80 * DAY)
        report = pe.purge_tasks([self.tasks], delete=True)
        self.assertEqual(report["eligible"], [])
        self.assertTrue(fresh.is_file())

    def test_links_are_never_followed(self) -> None:
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        real = make_task(self.base, "linked-task")       # a real task folder outside the root
        (self.tasks / "linked-task").symlink_to(real, target_is_directory=True)
        inner = make_task(self.tasks, "has-inner-link")
        (inner / "peek").symlink_to(outside, target_is_directory=True)
        age(inner, 90)

        report = pe.purge_tasks([self.tasks], delete=True)

        self.assertEqual(self.names(report), ["has-inner-link"])
        self.assertFalse(inner.exists())
        self.assertTrue((outside / "keep.txt").is_file())          # the link went, its target stayed
        self.assertTrue((real / "task.yaml").is_file())            # a linked task folder is kept
        self.assertEqual(report["kept"], {"a link, not a folder": 1})

    def test_contract_goes_last_so_a_failed_run_leaves_a_recognizable_task(self) -> None:
        folder = make_task(self.tasks, "half")
        (folder / "notes.md").write_text("n", encoding="utf-8")  # deleted before the failure
        age(folder, 90)
        with mock.patch.object(pe.shutil, "rmtree", side_effect=OSError("busy")):
            report = pe.purge_tasks([self.tasks], delete=True)
        self.assertEqual(len(report["errors"]), 1)
        self.assertIs(report["eligible"][0]["deleted"], False)
        self.assertFalse((folder / "notes.md").exists())
        self.assertTrue((folder / "task.yaml").is_file())
        # The partial deletion modified the folder, so the remainder is kept for now ...
        again = pe.purge_tasks([self.tasks], delete=True)
        self.assertEqual(again["eligible"], [])
        self.assertEqual(again["kept"], {"idle under 60 days": 1})
        # ... and purged once it has been idle again.
        age(folder, 90)
        self.assertEqual(self.names(pe.purge_tasks([self.tasks], delete=True)), ["half"])
        self.assertFalse(folder.exists())

    def test_bad_arguments_delete_nothing(self) -> None:
        folder = make_task(self.tasks, "old-complete")
        with self.assertRaises(ValueError):
            pe.purge_tasks([self.tasks], older_than_days=0, delete=True)
        with self.assertRaises(ValueError):
            pe.purge_tasks([self.tasks, self.base / "missing"], delete=True)
        self.assertTrue(folder.is_dir())

    def test_command_line(self) -> None:
        folder = make_task(self.tasks, "old-complete")
        argv = ["--root", str(ROOT), "purge-tasks", "--tasks-root", str(self.tasks)]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(pe.main(argv), 0)
        self.assertIn("would delete 1", out.getvalue())
        self.assertIn("Nothing was deleted", out.getvalue())
        self.assertTrue(folder.is_dir())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(pe.main(argv + ["--older-than", "0"]), 2)
            self.assertTrue(folder.is_dir())
            self.assertEqual(pe.main(argv + ["--delete"]), 0)
        self.assertFalse(folder.exists())


if __name__ == "__main__":
    unittest.main()
