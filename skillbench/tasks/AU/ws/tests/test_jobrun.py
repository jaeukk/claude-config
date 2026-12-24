"""Tests of jobrun's ordinary use. Run: python3 -m unittest discover -s tests"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "jobrun.py"
USAGE = 'JOBRUN-USAGE {"account": "team", "model": "m1", "usage": {"output_tokens": 50}, "total_cost_usd": 0.25}'


class JobrunTest(unittest.TestCase):
    """Runs the command line in an empty folder."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        (self.dir / "brief.md").write_text("Say hello.\n")

    def tool(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(TOOL), *args], cwd=self.dir, capture_output=True, text=True, timeout=60
        )

    def run_worker(self, script: str, *args: str) -> subprocess.CompletedProcess:
        return self.tool("run", "--id", "j1", "--brief", "brief.md", *args, "--", "sh", "-c", script)

    def job(self) -> dict:
        return json.loads((self.dir / "jobs/j1/job.json").read_text())

    def test_a_good_run_is_recorded_and_published(self) -> None:
        done = self.run_worker(f"echo hello; echo '{USAGE}'", "--out", "result.md")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((self.dir / "result.md").read_text().strip(), "hello")
        self.assertEqual(self.job()["status"], "complete")
        self.assertFalse((self.dir / "jobs/j1/claim.json").exists())
        summary = json.loads(done.stderr.split("jobrun: ")[1])
        self.assertEqual(summary["attempts"][0]["total_cost_usd"], 0.25)

    def test_a_failed_worker_gives_its_exit_code(self) -> None:
        done = self.run_worker("echo half; exit 7", "--out", "result.md")
        self.assertEqual(done.returncode, 7)
        self.assertFalse((self.dir / "result.md").exists())
        self.assertEqual(self.job()["status"], "failed")

    def test_a_second_run_with_the_same_id_is_refused(self) -> None:
        self.run_worker("echo one")
        before = self.job()
        self.assertEqual(self.run_worker("echo two").returncode, 2)
        self.assertEqual(self.job(), before)

    def test_a_timeout(self) -> None:
        self.assertEqual(self.run_worker("exec sleep 20", "--timeout", "0.5").returncode, 124)

    def test_a_claim_keeps_others_out(self) -> None:
        self.run_worker("echo one")
        self.assertEqual(self.tool("claim", "--job", "jobs/j1", "--owner", "a").returncode, 0)
        self.assertEqual(self.tool("claim", "--job", "jobs/j1", "--owner", "b").returncode, 2)
        self.assertEqual(self.tool("release", "--job", "jobs/j1", "--owner", "b").returncode, 2)
        self.assertEqual(self.tool("release", "--job", "jobs/j1", "--owner", "a").returncode, 0)

    def test_the_review_budget(self) -> None:
        self.run_worker("echo one", "--review-budget", "1")
        review = ("review", "--job", "jobs/j1", "--brief", "brief.md", "--", "echo", "fine")
        self.assertEqual(self.tool(*review).returncode, 0)
        self.assertEqual(self.tool(*review).returncode, 2)

    def test_the_report(self) -> None:
        self.run_worker(f"echo hello; echo '{USAGE}'")
        event = {"account": "team", "model": "m1", "classification": "ok", "total_cost_usd": 0.5}
        self.assertEqual(self.tool("note-attempt", "--job", "jobs/j1", "--event", json.dumps(event)).returncode, 0)
        totals = json.loads(self.tool("report", "--json").stdout)["totals"]
        self.assertEqual((totals["attempts"], totals["cost_usd"], totals["external"]), (2, 0.75, 1))


if __name__ == "__main__":
    unittest.main()
