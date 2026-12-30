"""Tests of add_task.py on a small vault in a temporary folder.

Run: python3 -m unittest ~/.claude/skills/add-task/scripts/test_add_task.py
"""

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "add_task", Path(__file__).with_name("add_task.py")
)
at = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(at)

TODAY = date(2026, 12, 26)  # a Saturday
MONTHLY = """---
tags: [monthly]
# not a heading
---
# Month of December 2026

## Goals (Dashboard)
```dataviewjs
# not a heading either
- [ ] not a task #task
```

### New or Redistributed Goals in this monthly note
Intro sentence.

- [ ] Plan the next year #task ➕ 2026-12-14 🛫 2026-12-14 📅 2026-12-31 ^plan-2027
- [ ] Review a paper #task ➕ 2026-12-18 🛫 2026-12-18 📅 2027-01-07 ^ref-one
\t- [ ] first round #task ➕ 2026-12-18 🛫 2026-12-18 📅 2026-12-30 ^ref-one-first

### LLM Wiki
- [ ] wiki item #task ➕ 2026-12-14 ^wiki-item

## Monthly Log
"""
PLAN = """# Demo — Research Plan

## Uniform mixing
One sentence that states the question.

* [ ] Group-meeting follow-ups (2026-12-14) #task ➕ 2026-12-14 ⏳ 2026-12-15 ^mtg1214
\t* [x] Relate the radius to a distance #task ➕ 2026-12-14 ✅ 2026-12-18 ^mtg1214-distance
\t* [ ] Assign colors after relaxation #task ➕ 2026-12-14 ^mtg1214-lloyd
* [ ] Decide the kernel shape #task ➕ 2026-12-18 ^eye-kernel

### MISC
* [ ] misc item #task ➕ 2026-12-01 ^misc-item

## Uniform packing

## Tasks
"""
DAILY = """# Saturday, December 26th 2026

## Brain dumps
Add your top tasks.

```dataviewjs
await dv.view("99_SYSTEM/scripts/dv/braindump");
```
- [ ] Compile achievements %% src: 60_Logs/04_Yearly/2026.md#^bdc15t %% %% mid: m0agqts7x %% %% pushed: 0 %% [🍅:: 0/1]

## Machines

## Daily Log
"""
# The expressions of braindump.js that a copy must satisfy; test_same_as_braindump_js guards the transcription.
JS_SRC = r"%%\s*src:\s*(.+)#\^([A-Za-z0-9-]+)\s*%%"
JS_MID = r"%%\s*mid:\s*([A-Za-z0-9-]+)\s*%%"
JS_PUSHED = r"%%\s*pushed:\s*(\d+)\s*%%"
JS_POMO = r"\[🍅::\s*(\d+)\s*\/\s*(\d+)\s*\]"


class Vault(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = Path(tmp.name).resolve() / "vault"
        self.files = {
            "20_Notes_Policy.md": "policy\n",
            "60_Logs/03_Monthly/2026-12.md": MONTHLY,
            "60_Logs/04_Yearly/2026.md": "# 2026\n\n## Goals\n- [ ] Compile achievements #task ^bdc15t\n",
            "60_Logs/01_Daily/2026-12-26.md": DAILY,
            "10_Projects/10_Active/Demo/ResearchPlan.md": PLAN,
            "10_Projects/10_Active/Other/ResearchPlan.md": "# Other\n\n## Tasks\n- [ ] x #task ^taken-elsewhere\n",
        }
        for rel, text in self.files.items():
            (self.vault / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.vault / rel).write_bytes(text.encode())
        old = os.environ.get("OBSIDIAN_VAULT")
        os.environ["OBSIDIAN_VAULT"] = str(self.vault)
        self.addCleanup(
            lambda: (
                os.environ.pop("OBSIDIAN_VAULT")
                if old is None
                else os.environ.update(OBSIDIAN_VAULT=old)
            )
        )

    def run_add(self, *argv, code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = at.main(["add", *argv], today=TODAY)
        self.assertEqual(got, code, err.getvalue())
        return json.loads(out.getvalue()) if code == 0 else err.getvalue()

    def text(self, rel):
        return (self.vault / rel).read_bytes().decode()

    def state(self):
        return {
            str(p): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(self.vault.rglob("*"))
            if p.is_file()
        }

    def only_inserted(self, rel, line, after):
        """The note equals its original with ``line`` put directly after the line that starts with ``after``."""
        before = self.files[rel].split("\n")
        i = next(n for n, raw in enumerate(before) if raw.startswith(after))
        self.assertEqual(
            self.text(rel).split("\n"), [*before[: i + 1], line, *before[i + 1 :]]
        )


class Dates(unittest.TestCase):
    def test_forms(self):
        for expr, want in {
            "2026-12-31": "2026-12-31", "today": "2026-12-26", "Tomorrow": "2026-12-27", "Monday": "2026-12-28",
            "next Sunday": "2026-12-27", "on Fri": "2027-01-01", "Saturday": "2026-12-26", "this Sat": "2026-12-26", "next Saturday": "2027-01-02", "next Monday": "2026-12-28", "Dec. 31": "2026-12-31",
            "Dec. 26": "2026-12-26", "Dec. 15": "2027-12-15", "Jan 24": "2027-01-24", "Nov. 1st": "2027-11-01",
            "12/31": "2026-12-31", "11-10": "2027-11-10", "15 December 2026": "2026-12-15", "Jan 24, 2028": "2028-01-24",
            "Feb 29": "2028-02-29", "Sept. 9": "2027-09-09",
        }.items():  # fmt: skip
            self.assertEqual(str(at.resolve_date(expr, TODAY)), want, expr)

    def test_unreadable(self):
        for expr in (
            "someday",
            "Feb 30",
            "13/40",
            "",
            "next week",
            "Ma 5",
            "2026-13-01",
            "5",
        ):
            with self.assertRaises(at.Refusal, msg=expr):
                at.resolve_date(expr, TODAY)


class Add(Vault):
    def test_monthly_default_section(self):
        r = self.run_add(
            "--to",
            "monthly",
            "--text",
            " report the trip to Busan ",
            "--due",
            "Monday",
            "--id",
            "trip-report",
        )
        line = "- [ ] report the trip to Busan #task ➕ 2026-12-26 🛫 2026-12-26 📅 2026-12-28 ^trip-report"
        self.only_inserted("60_Logs/03_Monthly/2026-12.md", line, "\t- [ ] first round")
        self.assertEqual((r["file"], r["id"], r["task"], r["due"], r["dump"]),
                         ("60_Logs/03_Monthly/2026-12.md", "trip-report", line, "2026-12-28 Monday", None))  # fmt: skip
        self.assertEqual(self.text(r["file"]).split("\n")[r["line"] - 1], line)

    def test_headings_skip_front_matter_and_fences(self):
        self.assertEqual([h[2] for h in at.headings(MONTHLY.split("\n"))], [
            "Month of December 2026", "Goals (Dashboard)", "New or Redistributed Goals in this monthly note",
            "LLM Wiki", "Monthly Log"])  # fmt: skip
        r = self.run_add(
            "--to",
            "monthly",
            "--under",
            "Goals (Dashboard)",
            "--text",
            "after the fence",
            "--due",
            "Monday",
        )
        self.assertTrue(r["task"].startswith("- [ ] after the fence"))
        got = self.text("60_Logs/03_Monthly/2026-12.md").split("\n")
        i = got.index(r["task"])
        self.assertEqual(
            (got[i - 1], got[i + 1], got[:i] + got[i + 1 :]),
            ("```", "", MONTHLY.split("\n")),
        )

    def test_all_fields_in_order(self):
        r = self.run_add("--to", "monthly", "--under", "llm wiki", "--text", "see [[A|b]] and [x](http://y)", "--start",
                         "tomorrow", "--scheduled", "12/29", "--due", "Dec. 31", "--pomodoros", "5")  # fmt: skip
        self.assertEqual(r["task"], "- [ ] see [[A|b]] and [x](http://y) [🍅:: 0/5] #task ➕ 2026-12-26 🛫 2026-12-27 "
                                    "⏳ 2026-12-29 📅 2026-12-31 ^see-and-x")  # fmt: skip
        self.only_inserted(
            "60_Logs/03_Monthly/2026-12.md", r["task"], "- [ ] wiki item"
        )

    def test_plan_section_keeps_bullet_and_skips_deeper_heading(self):
        r = self.run_add(
            "--to",
            "plan:demo",
            "--under",
            "Uniform mixing",
            "--text",
            "sweep the patch size",
            "--due",
            "12/30",
        )
        self.assertTrue(r["task"].startswith("* [ ] sweep the patch size #task"))
        self.only_inserted(
            "10_Projects/10_Active/Demo/ResearchPlan.md",
            r["task"],
            "* [ ] Decide the kernel shape",
        )

    def test_plan_default_and_empty_sections(self):
        r = self.run_add(
            "--to", "plan:Demo", "--text", "first task", "--due", "tomorrow"
        )
        self.only_inserted(
            "10_Projects/10_Active/Demo/ResearchPlan.md", r["task"], "## Tasks"
        )
        self.assertTrue(r["task"].startswith("- [ ] first task"))
        r = self.run_add(
            "--to",
            "plan:Demo",
            "--under",
            "Uniform packing",
            "--text",
            "second task",
            "--due",
            "tomorrow",
        )
        self.assertEqual(
            self.text(r["file"]).split("\n")[r["line"] - 2], "## Uniform packing"
        )

    def test_subtasks(self):
        r = self.run_add(
            "--to",
            "plan:Demo",
            "--parent",
            "^mtg1214",
            "--id",
            "mtg1214-grid",
            "--text",
            "c",
            "--due",
            "12/30",
        )
        self.assertTrue(
            r["task"].startswith("* [ ] c #task")
            and r["task"].endswith("^mtg1214-grid")
        )
        self.only_inserted(
            "10_Projects/10_Active/Demo/ResearchPlan.md",
            "\t" + r["task"],
            "\t* [ ] Assign colors",
        )
        r = self.run_add(
            "--to",
            "plan:Demo",
            "--parent",
            "eye-kernel",
            "--text",
            "child of a leaf",
            "--due",
            "12/30",
        )
        self.assertEqual(self.text(r["file"]).split("\n")[r["line"] - 2 : r["line"]],
                         ["* [ ] Decide the kernel shape #task ➕ 2026-12-18 ^eye-kernel", "\t" + r["task"]])  # fmt: skip

    def test_parent_names_the_note(self):
        r = self.run_add(
            "--parent", "mtg1214", "--text", "found without --to", "--due", "12/30"
        )
        self.assertEqual(r["file"], "10_Projects/10_Active/Demo/ResearchPlan.md")
        self.only_inserted(r["file"], "\t" + r["task"], "\t* [ ] Assign colors")

    def test_text_is_kept_exactly(self):
        text = r"""compare $\Delta E^*_{ab}$ with "the {old} fit" in `a\b` and $(echo hi), then x^2"""
        r = self.run_add(
            "--to", "monthly", "--text", text, "--due", "Monday", "--id", "exact"
        )
        self.assertEqual(
            r["task"],
            f"- [ ] {text} #task ➕ 2026-12-26 🛫 2026-12-26 📅 2026-12-28 ^exact",
        )
        self.assertIn(
            ("\n" + r["task"] + "\n").encode(), (self.vault / r["file"]).read_bytes()
        )

    def test_collision_is_located(self):
        said = self.run_add(
            "--to",
            "monthly",
            "--text",
            "t",
            "--due",
            "tomorrow",
            "--id",
            "taken-elsewhere",
            code=2,
        )
        self.assertIn("10_Projects/10_Active/Other/ResearchPlan.md:4", said)

    def test_wrong_vault_override_is_refused(self):
        # A dry run on purpose: without the check under test the resolver falls back to the owner's real
        # vault, and this test must not be able to write there.
        before = self.state()
        os.environ["OBSIDIAN_VAULT"] = str(
            self.vault / "60_Logs"
        )  # set, but not a vault
        said = self.run_add(
            "--to", "monthly", "--text", "t", "--due", "tomorrow", "--dry-run", code=2
        )
        os.environ["OBSIDIAN_VAULT"] = str(self.vault)
        self.assertIn("is not a vault", said)
        self.assertEqual(self.state(), before)

    def test_links_and_outside_paths_are_refused(self):
        outside = self.vault.parent / "outside.md"
        outside.write_text(MONTHLY, encoding="utf-8")
        for rel in ("60_Logs/03_Monthly/2026-12.md", "60_Logs/01_Daily/2026-12-26.md"):
            (self.vault / rel).unlink()
            (self.vault / rel).symlink_to(outside)
        self.assertIn(
            "a link or lies outside",
            self.run_add("--to", "monthly", "--text", "t", "--due", "tomorrow", code=2),
        )
        r = self.run_add(
            "--to", "plan:Demo", "--text", "t", "--due", "tomorrow", "--dump"
        )
        self.assertIn("not added:", r["dump"])
        self.assertEqual(outside.read_text(encoding="utf-8"), MONTHLY)
        self.assertTrue((self.vault / "60_Logs/03_Monthly/2026-12.md").is_symlink())

    def test_automatic_id_is_unique(self):
        r = self.run_add("--to", "monthly", "--text", "Plan 2027", "--due", "tomorrow")
        self.assertEqual(r["id"], "plan-2027-2")
        self.assertEqual(
            self.run_add(
                "--to", "monthly", "--text", "예산 서류 제출", "--due", "tomorrow"
            )["id"],
            "task-20261226",
        )

    def test_refusals_write_nothing(self):
        before = self.state()
        ok = ["--to", "monthly", "--due", "tomorrow"]
        for bad in (
            "a %% b",
            "a | b",
            "a [b",
            "x #task",
            "due 📅 soon",
            "two\nlines",
            "a ^some-id",
            "  ",
        ):
            self.run_add(*ok, "--text", bad, code=2)
        for argv in (
            [
                "--to",
                "monthly",
                "--text",
                "t",
                "--due",
                "2026-12-20",
            ],  # due before start
            ["--to", "monthly", "--text", "t", "--due", "tomorrow", "--start", "12/30"],
            ["--to", "monthly", "--text", "t", "--due", "someday"],
            [
                "--to",
                "monthly",
                "--text",
                "t",
                "--due",
                "tomorrow",
                "--under",
                "No such heading",
            ],
            [
                "--to",
                "monthly",
                "--text",
                "t",
                "--due",
                "tomorrow",
                "--under",
                "o",
            ],  # several headings contain it
            [
                "--to",
                "monthly",
                "--text",
                "t",
                "--due",
                "tomorrow",
                "--id",
                "taken-elsewhere",
            ],
            ["--to", "monthly", "--text", "t", "--due", "tomorrow", "--id", "bad id"],
            ["--to", "monthly", "--text", "t", "--due", "tomorrow", "--pomodoros", "0"],
            [
                "--to",
                "monthly:2027-01",
                "--text",
                "t",
                "--due",
                "tomorrow",
            ],  # no such note; never created
            [
                "--to",
                "monthly",
                "--text",
                "t",
                "--due",
                "tomorrow",
                "--parent",
                "mtg1214",
            ],  # parent is in the plan
            [
                "--to",
                "plan:Demo",
                "--text",
                "t",
                "--due",
                "tomorrow",
                "--parent",
                "mtg1214",
                "--under",
                "Tasks",
            ],
            ["--to", "plan:Nowhere", "--text", "t", "--due", "tomorrow"],
            [
                "--to",
                "yearly",
                "--text",
                "t",
                "--due",
                "tomorrow",
            ],  # no default heading
            ["--to", "weekly", "--text", "t", "--due", "tomorrow"],
            ["--text", "t", "--due", "tomorrow"],  # neither --to nor --parent
            ["--text", "t", "--due", "tomorrow", "--parent", "no-such-task"],
        ):
            self.assertIn("nothing written", self.run_add(*argv, code=2), argv)
        self.assertEqual(self.state(), before)

    def test_dry_run_writes_nothing(self):
        before = self.state()
        r = self.run_add(
            "--to", "monthly", "--text", "t", "--due", "tomorrow", "--dump", "--dry-run"
        )
        self.assertEqual((r["written"], self.state()), (False, before))
        self.assertTrue(
            r["task"].endswith("^t")
            and r["dump"].startswith("60_Logs/01_Daily/2026-12-26.md line")
        )

    def test_line_endings_are_kept(self):
        path = self.vault / "60_Logs/03_Monthly/2026-12.md"
        path.write_bytes(MONTHLY.replace("\n", "\r\n").encode())
        r = self.run_add("--to", "monthly", "--text", "t", "--due", "tomorrow")
        self.assertEqual(path.read_bytes().decode(), MONTHLY.replace("\n", "\r\n").replace(
            "^ref-one-first\r\n", f"^ref-one-first\r\n{r['task']}\r\n"))  # fmt: skip
        plan = self.vault / "10_Projects/10_Active/Demo/ResearchPlan.md"
        plan.write_bytes(b"# P\n\n## Tasks\n- [ ] last line #task ^last")
        r = self.run_add("--to", "plan:Demo", "--text", "t2", "--due", "tomorrow")
        self.assertEqual(
            plan.read_bytes().decode(),
            f"# P\n\n## Tasks\n- [ ] last line #task ^last\n{r['task']}",
        )

    def test_file_changed_meanwhile(self):
        path = self.vault / "60_Logs/03_Monthly/2026-12.md"
        raw, lines = at._read(path)
        path.write_bytes(raw + b"another session wrote this\n")
        with self.assertRaises(at.Refusal):
            at.insert_line(path, raw, lines, 3, "- [ ] lost update")
        self.assertEqual(path.read_bytes(), raw + b"another session wrote this\n")
        self.assertEqual([p.name for p in path.parent.iterdir()], ["2026-12.md"])


class Dump(Vault):
    def test_copy_in_daily_note(self):
        r = self.run_add(
            "--to",
            "monthly",
            "--text",
            "report  the trip",
            "--due",
            "Monday",
            "--id",
            "trip",
            "--pomodoros",
            "3",
            "--dump",
        )
        daily = "60_Logs/01_Daily/2026-12-26.md"
        copy = self.text(daily).split("\n")[int(r["dump"].rsplit(" ", 1)[1]) - 1]
        self.only_inserted(daily, copy, "- [ ] Compile achievements")
        self.assertEqual(
            re.search(JS_SRC, copy).groups(), ("60_Logs/03_Monthly/2026-12.md", "trip")
        )
        self.assertRegex(re.search(JS_MID, copy).group(1), r"^m[0-9a-z]{8}$")
        self.assertEqual(re.search(JS_PUSHED, copy).group(1), "0")
        self.assertEqual(
            re.search(JS_POMO + "$", copy).groups(), ("0", "3")
        )  # the timer reads the field at the line end
        self.assertTrue(
            copy.startswith("- [ ] report the trip %% src:") and "#task" not in copy
        )

    def test_copy_not_possible_still_adds_the_task(self):
        self.run_add("--to", "monthly", "--text", "same", "--due", "Monday", "--dump")
        r = self.run_add(
            "--to", "monthly", "--text", "same", "--due", "Monday", "--dump"
        )
        self.assertEqual(
            (r["dump"], r["id"]), ("not added: already in Brain dumps", "same-2")
        )
        self.assertEqual(
            self.text("60_Logs/01_Daily/2026-12-26.md").count("- [ ] same %%"), 1
        )
        copy = next(
            line
            for line in self.text("60_Logs/01_Daily/2026-12-26.md").split("\n")
            if line.startswith("- [ ] same %%")
        )
        self.assertTrue(
            copy.endswith("%% pushed: 0 %% [🍅:: 0/1]"), copy
        )  # no estimate: one Pomodoro
        (self.vault / "60_Logs/01_Daily/2026-12-26.md").unlink()
        r = self.run_add(
            "--to", "monthly", "--text", "third", "--due", "Monday", "--dump"
        )
        self.assertIn("not added: today's daily note", r["dump"])
        self.assertIn("^third", self.text("60_Logs/03_Monthly/2026-12.md"))

    def test_dumped_task_gets_a_dash_and_the_dashboard_reads_both_lines(self):
        """The copy is read back, and its source found, by the functions of the vault's braindump.js itself."""
        r = self.run_add("--to", "plan:Demo", "--under", "Uniform mixing", "--text", "sweep the size", "--due", "12/30",
                         "--pomodoros", "2", "--dump")  # fmt: skip
        self.assertTrue(
            r["task"].startswith("- [ ] sweep the size [🍅:: 0/2] #task")
        )  # a dash among star items
        self.only_inserted(r["file"], r["task"], "* [ ] Decide the kernel shape")
        js = Path.home() / "20_Notes/99_SYSTEM/scripts/dv/braindump.js"
        if not js.is_file() or not shutil.which("node"):
            self.skipTest("needs node and the vault's braindump.js")
        script = """
            const fs = require("fs"), vm = require("vm");
            const [js, daily, source, id] = process.argv.slice(1);
            const code = fs.readFileSync(js, "utf8");
            const head = code.slice(0, code.indexOf("// --- UI: drop zone"));
            const tail = code.match(/const SRC_TASK = [^\\n]*\\nconst findByPtr = [\\s\\S]*?\\n};\\n/)[0];
            const ctx = {console, dv: {current: () => ({file: {path: "x.md"}})},
                         app: {vault: {getAbstractFileByPath: () => null}, metadataCache: {getFileCache: () => null}}};
            vm.runInNewContext(head + tail + "\\nthis.t = {sectionItems, mkLine, findByPtr, SRC_TASK};", ctx);
            const dl = fs.readFileSync(daily, "utf8").split("\\n"), sl = fs.readFileSync(source, "utf8").split("\\n");
            const mine = ctx.t.sectionItems(dl).filter(x => x.src && x.src.id === id), it = mine[0], at = ctx.t.findByPtr(null, sl, id);
            console.log(JSON.stringify({n: mine.length, it, rebuilt: it && ctx.t.mkLine(it.text, it.est, it.src, it.mid),
                                        source: at >= 0 ? sl[at] : null, isTask: at >= 0 && ctx.t.SRC_TASK.test(sl[at])}));
        """
        daily = self.vault / "60_Logs/01_Daily/2026-12-26.md"
        got = json.loads(subprocess.run(["node", "-e", script, str(js), str(daily), str(self.vault / r["file"]), r["id"]],
                                        check=True, capture_output=True, text=True).stdout)  # fmt: skip
        it = got["it"]
        self.assertEqual((got["n"], it["text"], it["act"], it["est"], it["pushed"], it["src"]),
                         (1, "sweep the size", 0, 2, 0, {"path": r["file"], "id": r["id"]}))  # fmt: skip
        self.assertEqual(
            (got["rebuilt"], got["source"], got["isTask"]),
            (it["line"], r["task"], True),
        )

    def test_mid_avoids_those_in_the_note(self):
        rng = random.Random(1)
        first = at.mirror_line("t", "a.md", "x", 1, set(), random.Random(1))
        taken = {re.search(JS_MID, first).group(1)}
        self.assertNotIn(
            re.search(JS_MID, at.mirror_line("t", "a.md", "x", 1, taken, rng)).group(1),
            taken,
        )

    def test_same_as_braindump_js(self):
        js = Path.home() / "20_Notes/99_SYSTEM/scripts/dv/braindump.js"
        if not js.is_file():
            self.skipTest("the vault's braindump.js is not on this machine")
        source = js.read_text(encoding="utf-8")
        for expression in (JS_SRC, JS_MID, JS_PUSHED, JS_POMO):
            self.assertIn(f"/{expression}/", source)
        self.assertIn("` %% pushed: 0 %% [🍅:: 0/${est}]`", source)


class Boundaries(Vault):
    """Cases found by the independent review of 2026-12-26."""

    PLAN_REL = "10_Projects/10_Active/Demo/ResearchPlan.md"
    MONTH_REL = "60_Logs/03_Monthly/2026-12.md"
    DAILY_REL = "60_Logs/01_Daily/2026-12-26.md"

    def test_empty_vault_override_is_refused(self):
        # A dry run on purpose, as in test_wrong_vault_override_is_refused.
        before = self.state()
        os.environ["OBSIDIAN_VAULT"] = ""
        said = self.run_add(
            "--to", "monthly", "--text", "t", "--due", "tomorrow", "--dry-run", code=2
        )
        self.assertIn("is not a vault", said)
        self.assertEqual(self.state(), before)

    def test_subtask_goes_after_children_that_follow_a_blank_line(self):
        plan = self.vault / self.PLAN_REL
        # the existing subtasks are indented with spaces: the new one must copy that, not a tab
        plan.write_text(
            PLAN.replace("^mtg1214\n", "^mtg1214\n\n").replace("\t* ", "    * "),
            encoding="utf-8",
        )
        self.run_add("--parent", "mtg1214", "--id", "mtg1214-new", "--text", "c", "--due", "12/30")  # fmt: skip
        lines = self.text(self.PLAN_REL).split("\n")
        at_new = next(i for i, x in enumerate(lines) if x.endswith("^mtg1214-new"))
        self.assertTrue(lines[at_new - 1].endswith("^mtg1214-lloyd"), lines)
        self.assertTrue(lines[at_new].startswith("    * [ ] c "), lines[at_new])
        self.assertTrue(lines[at_new + 1].endswith("^eye-kernel"), lines)

    def test_default_section_needs_the_exact_heading(self):
        plan = self.vault / self.PLAN_REL
        plan.write_text(PLAN.replace("## Tasks\n", "## Completed tasks\n"), encoding="utf-8")  # fmt: skip
        before = self.state()
        said = self.run_add("--to", "plan:Demo", "--text", "t", "--due", "tomorrow", code=2)  # fmt: skip
        self.assertIn('no heading matches "Tasks"', said)
        self.assertEqual(self.state(), before)
        r = self.run_add("--to", "plan:Demo", "--under", "completed", "--text", "t", "--due", "tomorrow")  # fmt: skip
        self.assertTrue(r["written"])  # a section the owner names may match in part

    def test_parent_is_a_checkbox_item_outside_code(self):
        month = self.vault / self.MONTH_REL
        month.write_text(
            MONTHLY
            + "\n- a caption ^caption\n```\n- [ ] example #task ^example\n```\n",
            encoding="utf-8",
        )
        before = self.state()
        for parent in ("caption", "example"):
            said = self.run_add("--parent", parent, "--text", "c", "--due", "tomorrow", code=2)  # fmt: skip
            self.assertIn("0 task lines", said)
        self.assertEqual(self.state(), before)

    def test_sample_list_in_a_fence_does_not_set_the_subtask_style(self):
        month = self.vault / self.MONTH_REL
        month.write_text(
            MONTHLY
            + "\n- [ ] packet #task ^packet\n    ```\n        * [ ] sample\n    ```\n\n    - [ ] real child #task ^packet-child\n",
            encoding="utf-8",
        )
        self.run_add("--parent", "packet", "--id", "packet-new", "--text", "c", "--due", "tomorrow")  # fmt: skip
        new = next(
            x
            for x in self.text(self.MONTH_REL).split("\n")
            if x.endswith("^packet-new")
        )
        self.assertTrue(new.startswith("    - [ ] c "), new)

    def test_brackets_in_the_wrong_order_are_refused(self):
        said = self.run_add("--to", "monthly", "--text", "the proof] [copy", "--due", "tomorrow", code=2)  # fmt: skip
        self.assertIn("brackets", said)

    @unittest.skipIf(os.geteuid() == 0, "root writes into a read-only folder")
    def test_daily_folder_not_writable_still_reports_the_task(self):
        folder = (self.vault / self.DAILY_REL).parent
        folder.chmod(0o500)
        self.addCleanup(folder.chmod, 0o700)
        r = self.run_add("--to", "monthly", "--text", "t", "--due", "tomorrow", "--dump")  # fmt: skip
        self.assertIn("not added", r["dump"])
        self.assertIn("^t\n", self.text(self.MONTH_REL))
        self.assertEqual(self.text(self.DAILY_REL), DAILY)

    def test_daily_note_with_crlf_gets_no_copy(self):
        daily = self.vault / self.DAILY_REL
        daily.write_bytes(DAILY.replace("\n", "\r\n").encode())
        before = daily.read_bytes()
        r = self.run_add("--to", "monthly", "--text", "t", "--due", "tomorrow", "--dump")  # fmt: skip
        self.assertIn("not added", r["dump"])
        self.assertIn("CRLF", r["dump"])
        self.assertEqual(daily.read_bytes(), before)
        self.assertIn("^t\n", self.text(self.MONTH_REL))


if __name__ == "__main__":
    unittest.main()
