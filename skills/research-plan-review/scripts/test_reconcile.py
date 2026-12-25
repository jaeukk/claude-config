"""Synthetic checks for weekly review retrieval and citation validation."""

import datetime as dt
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from reconcile import _review, _verify

DAY = dt.date(2026, 11, 19)


class ReviewTests(unittest.TestCase):
    """Exercise ordinary tasks, false matches and stale evidence."""

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.plan = self.root / "ResearchPlan.md"
        self.plan.write_text("""- [ ] Test copper disk n=3 #task ^a
- [x] Orange apple #task ✅ 2026-01-01
- [ ] Read copper survey `#task`
- [ ] Secret %% #task %%
```
- [ ] Copper #task ^example
```
""")
        self.note = self.root / "10_ResearchNotes/02_Confirmed/2026-11-18.md"
        self.note.parent.mkdir(parents=True)
        self.note.write_text("""# Notes
Copper disk n=3 completed [[ResearchPlan#^a]].
# Next Steps
- Compare silver foil absorption.
""")

    def test_exact_citation_and_read_only(self):
        before = [p.stat().st_mtime_ns for p in [self.plan, self.note]]
        doc = _review(self.root, DAY, 7, [], 15)
        self.assertEqual((doc["open"], doc["matched"], len(doc["items"])), (1, 1, 2))
        _verify(doc, self.root, [])
        self.assertEqual(before, [p.stat().st_mtime_ns for p in [self.plan, self.note]])
        e = doc["items"][0]["evidence"][0]
        for k in ("path", "date", "line", "quote"):
            old = e[k]
            e[k] = str(old) + "wrong"
            with self.assertRaises(ValueError):
                _verify(doc, self.root, [])
            e[k] = old
        self.note.write_text("Replaced by a newer result.")
        with self.assertRaises(ValueError):
            _verify(doc, self.root, [])

    def test_no_future_copies_or_mispaired_numbers(self):
        self.assertFalse(_review(self.root, DAY.replace(day=17), 7, [], 15)["items"])
        self.note.write_text(
            "# Notes\nCopper disk n=30 completed.\nCopper disk n=3 verified %% src: ResearchPlan#^a %%\n"
        )
        self.assertFalse(_review(self.root, DAY, 7, [], 15)["items"])

    def test_abstention(self):
        for text in (
            "will run tomorrow",
            "failed",
            "not yet converged",
            "was reopened",
            "could be superseded",
        ):
            self.note.write_text("# Notes\nCopper disk n=3 " + text)
            row = _review(self.root, DAY, 7, [], 15)["items"][0]
            self.assertEqual(row["state"], " ")
            self.assertNotIn("decision", row)
            self.assertIn(text, row["evidence"][0]["quote"])

    def test_duplicate_note(self):
        dup = self.root / "10_ResearchNotes/01_NotConfirmed" / self.note.name
        dup.parent.mkdir()
        dup.write_bytes(self.note.read_bytes())
        result = _review(self.root, DAY, 7, [], 15)
        self.assertTrue(result["warnings"])
        self.assertFalse(result["items"])

    def test_bound_and_ambiguity(self):
        self.plan.write_text(
            "- [ ] Copper disk #task ^a\n  - [ ] Copper disk #task ^a\n" * 10
        )
        result = _review(self.root, DAY, 7, [], 15)
        self.assertEqual((len(result["items"]), result["omitted"]), (15, 6))
        self.assertIn("duplicate ID", result["items"][0]["cautions"])
        self.assertIn("open children", result["items"][0]["cautions"])

    def test_verified_tracker_is_only_a_follow_up(self):
        self.note.write_text("""# Notes
```sim-tracker
id: disk-1
host: della
scheduler: slurm
jobs: [{id: "123"}]
closure: {mode: verified_success, at: "2026-11-18"}
```
""")
        result = _review(self.root, DAY, 7, [], 15)
        _verify(result, self.root, [])
        self.assertEqual(result["items"][0]["tracker"], "disk-1")
        self.assertNotIn("decision", result["items"][0])


if __name__ == "__main__":
    unittest.main()
