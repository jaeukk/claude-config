"""Exercise tier changes through live consumers without invoking either vendor."""

from __future__ import annotations

import io
import json
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / "policy"
RESOLVE = runpy.run_path(str(POLICY / "model.py"))["resolve"]


class ModelMapTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.policy = self.root / "multiagent/policy"
        self.policy.mkdir(parents=True)
        shutil.copy(POLICY / "model.py", self.policy / "model.py")
        self.file = self.policy / "backends.yaml"
        self.data = json.loads((POLICY / "backends.yaml").read_text())
        self.save()

    def save(self) -> None:
        self.file.write_text(json.dumps(self.data))

    def test_all_backend_ids_and_native_agy(self) -> None:
        for backend, spec in self.data["backends"].items():
            self.assertEqual(RESOLVE(backend, self.file), spec["model"])
        for tier, model in self.data["native_tiers"]["agy"]["models"].items():
            self.assertEqual(RESOLVE("agy-" + tier, self.file), model)

    def test_cli_observes_change_and_never_falls_through(self) -> None:
        command = [sys.executable, str(self.policy / "model.py"), "codex-fast"]
        self.data["backends"]["codex-fast"]["model"] = "future-fast"
        self.save()
        self.assertEqual(
            subprocess.check_output(command, text=True).strip(), "future-fast"
        )
        for bad in ("", "-flag", "two words", "inherit", "bad:", None):
            self.data["backends"]["codex-fast"]["model"] = bad
            self.save()
            with self.assertRaisesRegex(ValueError, "codex-fast"):
                RESOLVE("codex-fast", self.file)
        self.file.unlink()
        result = subprocess.run(command, check=False, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")

    def test_wrong_provider_or_forbidden_account_is_refused(self) -> None:
        worker = self.data["backends"]["claude-core-team"]
        for key, bad in (
            ("host", "codex"),
            ("account", "private"),
            ("family", "gemini"),
            ("model", "claude-Fable-fixture"),
        ):
            with self.subTest(key=key), patch.dict(worker, {key: bad}):
                self.save()
                with self.assertRaises(ValueError):
                    RESOLVE("claude-core-team", self.file)

    def test_shared_agent_render_is_scoped_and_idempotent(self) -> None:
        source = ROOT.parent / "scripts/sync-agent-models.py"
        if not source.is_file():
            self.skipTest("project installation has no configuration installer")
        script = self.root / "scripts/sync-agent-models.py"
        script.parent.mkdir()
        shutil.copy(source, script)
        folder = self.root / "native agents"
        folder.mkdir()
        managed = folder / "agent.md"
        original = b"---\r\n# multiagent-backend: claude-mid\r\nmodel: before\r\n---\r\nmodel: body\r\n"
        managed.write_bytes(original)
        managed.chmod(0o640)
        other = folder / "personal.md"
        other.write_bytes(
            b"---\nmodel: personal\n---\n# multiagent-backend: claude-mid\n"
        )
        self.data["backends"]["claude-mid"]["model"] = "claude-fixture-future"
        self.save()
        command = [sys.executable, str(script), str(folder)]
        self.assertEqual(
            subprocess.run(
                [*command, "--check"], check=False, capture_output=True
            ).returncode,
            1,
        )
        self.assertEqual(managed.read_bytes(), original)
        subprocess.run(command, check=True, capture_output=True)
        self.assertEqual(
            managed.read_bytes(), original.replace(b"before", b"claude-fixture-future")
        )
        self.assertEqual(managed.stat().st_mode & 0o777, 0o640)
        self.assertIn(b"model: personal", other.read_bytes())
        self.assertEqual(subprocess.check_output(command), b"")
        managed.write_bytes(original)
        (folder / "bad.md").write_bytes(
            original.replace(b"claude-mid", b"claude-ceiling")
        )
        self.assertNotEqual(
            subprocess.run(command, check=False, capture_output=True).returncode, 0
        )
        self.assertEqual(managed.read_bytes(), original)

    def _worker(self):
        module = self.root / "multiagent/engine/accounts.py"
        module.parent.mkdir()
        shutil.copy(ROOT / "engine/accounts.py", module)
        self.data["backends"]["claude-core-team"]["model"] = "claude-team-fixture"
        self.data["backends"]["claude-core"]["model"] = "claude-private-fixture"
        self.save()
        return runpy.run_path(str(module))["main"]

    def test_rate_limit_uses_the_private_mapping_for_the_retry(self) -> None:
        main = self._worker()
        launched = []
        attempt = main.__globals__["Attempt"]

        def launch(command, directory, account, model):
            launched.append((command, account, model))
            team = account == "team"
            return attempt(
                account,
                str(directory),
                model,
                int(team),
                "rate_limited" if team else "ok",
                None,
                "",
                "",
            )

        with (
            patch("sys.stderr", new=io.StringIO()) as log,
            patch.dict(
                main.__globals__,
                {
                    "probe": lambda *a, **k: SimpleNamespace(
                        available=True, state="available", reason="ok"
                    ),
                    "run_supervised": launch,
                    "note_run_rate_limited": lambda *_: None,
                },
            ),
        ):
            self.assertEqual(main(["-p", "check"]), 0)
        records = [
            json.loads(line)["claude-worker"] for line in log.getvalue().splitlines()
        ]
        self.assertEqual(len(launched), 2)
        self.assertEqual(len(records), 2)
        for index, name in enumerate(("team", "private")):
            model = "claude-" + name + "-fixture"
            command, account, recorded_model = launched[index]
            self.assertEqual((account, recorded_model), (name, model))
            self.assertEqual(
                command,
                ["claude", "--model", model, "-p", "check", "--output-format", "json"],
            )
            self.assertEqual(
                (records[index]["account"], records[index]["model"]), (name, model)
            )

    def test_team_worker_selects_each_account_at_its_own_tier(self) -> None:
        main = self._worker()
        for account, expected in (
            ("private", "claude-private-fixture"),
            ("team", "claude-team-fixture"),
        ):
            with (
                patch("os.execvpe", side_effect=SystemExit) as launch,
                self.assertRaises(SystemExit),
            ):
                main(["--account", account])
            self.assertEqual(launch.call_args.args[1][2], expected)
        for selection in ("auto", "team"):
            for mode in ([], ["-p"]):
                with (
                    patch("sys.stderr", new=io.StringIO()) as message,
                    patch("os.execvpe") as interactive,
                    patch.dict(
                        main.__globals__,
                        {
                            "probe": lambda *a, **k: SimpleNamespace(
                                available=True, state="available", reason="ok"
                            ),
                            "run_supervised": self.fail,
                        },
                    ),
                ):
                    self.assertEqual(
                        main(["--account", selection, "--model", "fable", *mode]), 2
                    )
                    self.assertIn("Fable", message.getvalue())
                    interactive.assert_not_called()


if __name__ == "__main__":
    unittest.main()
