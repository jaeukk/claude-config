"""Check that upkeep_stamp.py keeps the other dates when it records one, and never overwrites a file it cannot read.

Run: python3 -m unittest ~/.claude/scripts/test_upkeep_stamp.py
"""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "upkeep_stamp", Path(__file__).with_name("upkeep_stamp.py")
)
us = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(us)


class Record(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "upkeep.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_dates_of_other_jobs_and_hosts_are_kept(self):
        us.record(self.path, "hangang_touch", "2026-12-21T10:30:14+09:00", "desk")
        us.record(self.path, "backup", "2026-12-22T09:00:00+09:00", "desk")
        us.record(self.path, "backup", "2026-12-23T09:00:00+09:00", "laptop")
        us.record(self.path, "backup", "2026-12-25T09:00:00+09:00", "desk")
        self.assertEqual(
            json.loads(self.path.read_text()),
            {
                "version": 1,
                "hangang_touch": "2026-12-21T10:30:14+09:00",
                "backup": {
                    "desk": "2026-12-25T09:00:00+09:00",
                    "laptop": "2026-12-23T09:00:00+09:00",
                },
            },
        )
        self.assertFalse(self.path.with_name("upkeep.json.tmp").exists())

    def test_unreadable_file_is_left_alone(self):
        for bad in ("{broken", "[]", '{"version": 2}', '{"version": 1, "backup": "x"}'):
            self.path.write_text(bad)
            with self.assertRaises(ValueError):
                us.record(self.path, "backup", "2026-12-25T09:00:00+09:00", "desk")
            self.assertEqual(self.path.read_text(), bad)

    def test_unknown_job(self):
        with self.assertRaises(ValueError):
            us.record(self.path, "touch", "2026-12-25T09:00:00+09:00", "desk")
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
