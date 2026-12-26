"""Check how task_session.py (`ct`) finds a task, places its session, names it and finds it again.

Run: python3 -m unittest ~/.claude/scripts/test_task_session.py
"""

import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "task_session", Path(__file__).with_name("task_session.py")
)
ts = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ts)

PLAN = "10_Projects/10_Active/Plasmonic/ResearchPlan.md"
MONTH = "60_Logs/03_Monthly/2026-12.md"


class Lookup(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.home = Path(self.dir.name)
        self.vault = self.home / "20_Notes"
        self.write(
            PLAN,
            "# Plan\n- [ ] Reply to Dr. Bae #task 📅 2026-12-18 ^reply-bae-sers\n- [ ] other #task ^reply-bae\n",
        )
        self.write(
            "10_Projects/10_Active/Plasmonic/README.md",
            "---\ncode_root: 10_Projects/10_Active/Plasmon/\n---\n",
        )
        self.write("10_Projects/20_Pending/NoCode/README.md", "---\ntitle: x\n---\n")
        self.write(MONTH, "- [ ] audit skills #task ^skills-audit\nnot a task ^loose\n")
        self.write(
            "60_Logs/01_Daily/2026-12-16.md",
            "- [ ] old copy %% src: " + PLAN + "#^reply-bae-sers %% ^nkdv\n",
        )
        self.write(
            "60_Logs/01_Daily/2026-12-18.md",
            "- [x] Reply to Dr. Bae %% src: "
            + PLAN
            + "#^reply-bae-sers %% %% mid: m1 %% [🍅:: 3/3] ^nkdv\n"
            "- [ ] viewing distance [[10_Projects/10_Active/Plasmonic/10_ResearchNotes/2026-12-14#x|n]] %% mid: m2 %% ^qmqz\n"
            "- [ ] no project here %% mid: m3 %% ^abcd\n"
            "- [ ] its task is gone %% src: " + MONTH + "#^deleted %% ^orph\n"
            "- [ ] in a project without code [[10_Projects/20_Pending/NoCode/x]] ^nocd\n",
        )
        (self.home / "10_Projects/10_Active/Plasmon").mkdir(parents=True)

    def tearDown(self):
        self.dir.cleanup()

    def write(self, rel: str, text: str) -> None:
        path = self.vault / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def one(self, task_id: str):
        found = ts.find_task(self.vault, task_id)
        self.assertEqual(len(found), 1, found)
        return found[0]

    def place(self, task, project=""):
        return ts.place(task, self.vault, self.home, self.home / "elsewhere", project)

    def test_plan_line_is_found_by_its_whole_id(self):
        t = self.one("reply-bae-sers")
        self.assertEqual((t.path, t.line, t.alias), (PLAN, 2, ""))
        self.assertEqual(self.one("reply-bae").line, 3)
        self.assertEqual(ts.find_task(self.vault, "reply"), [])
        self.assertEqual(ts.find_task(self.vault, "sers"), [])  # the end of another ID
        self.assertEqual(ts.find_task(self.vault, "loose"), [])  # not a checkbox line

    def test_daily_copy_leads_to_its_task(self):
        t = self.one(
            "nkdv"
        )  # the newest daily note; the task it copies; the copy's ID kept as alias
        self.assertEqual(
            (t.path, t.line, t.task_id, t.alias), (PLAN, 2, "reply-bae-sers", "nkdv")
        )
        self.assertEqual(
            self.place(t), (self.home / "10_Projects/10_Active/Plasmon", "plasmon")
        )

    def test_daily_line_without_a_task_behind_it(self):
        t = self.one("qmqz")  # no src: the project comes from the link in the line
        self.assertEqual(
            (t.path, t.task_id), ("60_Logs/01_Daily/2026-12-18.md", "qmqz")
        )
        self.assertEqual(self.place(t)[1], "plasmon")
        self.assertEqual(self.place(self.one("abcd")), (self.vault, "vault"))
        self.assertEqual(
            self.one("orph").task_id, "orph"
        )  # the src line no longer exists
        self.assertEqual(self.place(self.one("nocd")), (self.vault, "nocode"))

    def test_same_id_on_two_task_lines(self):
        self.write(
            "60_Logs/04_Yearly/2026.md",
            "- [ ] audit skills again #task ^skills-audit\n",
        )
        self.assertEqual(len(ts.find_task(self.vault, "skills-audit")), 2)

    def test_project_option(self):
        t = self.one("skills-audit")
        self.assertEqual(self.place(t), (self.vault, "vault"))
        self.assertEqual(self.place(t, "agent"), (self.home, "agent"))
        self.assertEqual(
            self.place(t, "Plasmonic"),
            (self.home / "10_Projects/10_Active/Plasmon", "plasmonic"),
        )
        self.assertEqual(
            self.place(t, "plasmon")[0], self.home / "10_Projects/10_Active/Plasmon"
        )
        self.assertEqual(
            self.place(t, "InnoCORE"), (self.home / "elsewhere", "innocore")
        )

    def test_name(self):
        self.assertEqual(
            ts.session_name("plasmon", "reply-bae-sers", []), "plasmon_reply-bae-sers"
        )
        self.assertEqual(
            ts.session_name("multi-stealthy", "qmqz", ["Viewing", "distance_(R)"]),
            "multi-stealthy_qmqz_viewing-distance-r",
        )
        self.assertEqual(ts.slug("Contact_Sensor"), "contact-sensor")


class History(unittest.TestCase):
    def test_sessions_of_a_task(self):
        def row(sid, text, t):
            return json.dumps(
                {
                    "sessionId": sid,
                    "display": text,
                    "timestamp": t * 1000,
                    "project": "/p/" + sid,
                }
            )

        def transcript(stores, sid, name="", cwd="", pad=0, mtime=100):
            rows = [json.dumps({"type": "last-prompt", "sessionId": sid}), "x" * pad]
            if name:
                rows.append(
                    json.dumps(
                        {"type": "custom-title", "customTitle": name},
                        separators=(",", ":"),
                    )
                )
            if cwd:
                rows.append(
                    json.dumps({"type": "user", "cwd": cwd}, separators=(",", ":"))
                )
            path = stores / "store" / (sid + ".jsonl")
            path.parent.mkdir(exist_ok=True)
            path.write_text("\n".join(rows) + "\n")
            os.utime(path, (mtime, mtime))

        rows = [
            row("renamed", "This session is for a task; ^nkdv", 150),
            row("renamed", "/rename plasmonic_nkdv_reply", 160),
            row("renamed-away", "/rename x_nkdv", 170),
            row("renamed-away", "/rename x_other", 180),
            row("longer-id", "/rename x_nkdv2_y", 190),
            row("only-mentions", "check the task ^nkdv", 200),
            "not json",
            row("deleted", "/rename p_nkdv_old", 50),
            row("started-renamed", "/rename something-else", 500),
            json.dumps(
                {
                    "sessionId": "no-folder",
                    "display": "/rename q_nkdv_keep",
                    "timestamp": 40000,
                }
            ),
        ]
        with tempfile.TemporaryDirectory() as d:
            history, stores = Path(d) / "history.jsonl", Path(d) / "projects"
            stores.mkdir()
            history.write_text("\n".join(rows) + "\n")
            # named at the start (`claude -n`), nothing typed: known only from its transcript
            transcript(
                stores,
                "started",
                "plasmon_reply-bae-sers",
                "/home/김/Plasmon",
                mtime=1000,
            )
            transcript(
                stores, "renamed", "an-earlier-name_zzz", mtime=600
            )  # /rename wins over the start name
            transcript(stores, "started-renamed", "plasmon_reply-bae-sers")
            transcript(stores, "no-folder", "its-start-name_zzz", "/w", mtime=10)
            transcript(stores, "title-too-deep", "p_nkdv", pad=ts.HEAD_BYTES)
            for sid in ("renamed-away", "longer-id", "only-mentions"):
                transcript(stores, sid)
            found = ts.sessions(history, stores, {"reply-bae-sers", "nkdv"})
            self.assertEqual(
                [(s.session_id, s.name, s.live) for s in found],
                [
                    (
                        "started",
                        "plasmon_reply-bae-sers",
                        True,
                    ),  # newest: by its transcript's time
                    ("renamed", "plasmonic_nkdv_reply", True),
                    ("deleted", "p_nkdv_old", False),
                    (
                        "no-folder",
                        "q_nkdv_keep",
                        True,
                    ),  # folder from the transcript, name kept
                ],
            )
            self.assertEqual(
                [s.folder for s in found],
                ["/home/김/Plasmon", "/p/renamed", "/p/deleted", "/w"],
            )
            self.assertEqual(ts.sessions(history, stores, {"nk"}), [])
            self.assertEqual(
                ts.sessions(Path(d) / "missing.jsonl", Path(d) / "none", {"nkdv"}), []
            )

    def test_opener_names_the_task_and_its_copy(self):
        text = ts.opener(
            ts.Task(PLAN, 2, "- [ ] x ^reply-bae-sers", "reply-bae-sers", "nkdv")
        )
        self.assertIn("^reply-bae-sers (~/20_Notes/" + PLAN + ", line 2)", text)
        self.assertIn("^nkdv", text)


if __name__ == "__main__":
    unittest.main()
