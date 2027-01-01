"""The second look of an examiner (exam_again): the scripts run again without a model, then one session that reads only what the fix round brought."""

import argparse
import contextlib
import io
import json
import shlex
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import exam_again, exam_rerun, merged_tests
from pipeline.configuration import project
from pipeline.configuration.entry_flow import RERUN_NOT_RUN, RERUN_THERE
from pipeline.exam_scripts import Shown
from tests.orch_harness import start_index_patch, stop_index_patch
from tests.support.entry_stage import FAULT, L7, L8, FixRoundDrive, report
from tests.support.tmpdirs import tracked_mkdtemp
from tests.test_exam_scripts import THERE

LOOK, AGAIN = "audit-exam-L7", "audit-exam-L7-2"
FIX = ("task-2", "L7: keep the rows", "Origin: fix-plan\nAnswers: audit-exam-L7/E1")


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


class SecondLookTest(FixRoundDrive, unittest.TestCase):
    """The stage driven to its end; the steps of the second look run their real command."""

    def setUp(self):
        super().setUp()
        self.plans = {"fix-plan-1": [FIX]}
        self.stage = Path(self.d, ".work/s")
        self.ran: dict[str, dict] = {}
        scripts = self.stage / "exam" / "L7"
        scripts.mkdir(parents=True)
        (scripts / "E1.sh").write_text(THERE, encoding="utf-8")

    def answer(self, d, text):
        self.ran[self.step_of(d)] = d
        if "exam_rerun.py" in d["prompt"] and d["agent"] == "script":
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                exam_rerun.main(shlex.split(d["prompt"])[3:])
            text = out.getvalue()
        return super().answer(d, text)

    def look(self, **answers):
        return self.drive({LOOK: [report("partly met", FAULT, word="FIXES")], **answers})

    def event(self, step):
        log = (self.stage / "orch.jsonl").read_text(encoding="utf-8").splitlines()
        return next(e for e in map(json.loads, reversed(log)) if e["ev"] == "report" and e["task"] == step)

    def test_a_fixed_finding_gets_one_session_after_the_rerun(self):
        order, _ = self.look()
        self.assertLess(order.index("task-2"), order.index("exam-rerun-2"))
        self.assertLess(order.index("exam-rerun-2"), order.index(AGAIN))
        again = self.ran[AGAIN]
        self.assertEqual(again["agent"], "examiner")
        self.assertIn("its script on the fixed code: fixed (GONE: 3 rows out)", again["prompt"])
        self.assertIn(FAULT["text"], again["prompt"])
        self.assertIn("- task-2: y", again["prompt"])
        self.assertNotIn("...stage/", again["prompt"])  # no diff of the whole stage
        self.assertEqual(self.event(AGAIN)["verdict"], "CLEAN")

    def test_a_finding_still_there_is_fixes_without_a_model_and_goes_to_the_lead(self):
        Path(self.d, "broken").touch()
        order, message = self.look()
        self.assertEqual(self.ran[AGAIN]["agent"], "script")
        event = self.event(AGAIN)
        self.assertEqual((event["role"], event["verdict"]), ("examiner", "FIXES"))
        self.assertIn(FAULT["text"], event["reason"])
        self.assertEqual((order[-1], order.count("fix-plan-1")), ("ask_main", 1))
        self.assertIn(AGAIN, message)
        self.assertIn(FAULT["text"], (self.stage / "audits" / f"{AGAIN}.md").read_text(encoding="utf-8"))

    def test_the_lead_fixes_it_and_the_scripts_run_again_on_the_new_head(self):
        Path(self.d, "broken").touch()
        heads = mock.patch.object(exam_again, "_head", side_effect=lambda *_: "new" if not Path(self.d, "broken").exists() else "old")
        with heads:
            self.look()
            Path(self.d, "broken").unlink()
            self.go("retry", "--step", AGAIN)
            order, _ = self.drive()
        self.assertEqual(order[:2], ["exam-rerun-2", AGAIN])
        self.assertEqual(self.ran[AGAIN]["agent"], "examiner")

    def test_a_script_that_cannot_run_is_left_to_the_examiner(self):
        (self.stage / "exam/L7/E1.sh").write_text("#!/bin/sh\nexit 3\n", encoding="utf-8")
        self.look()
        self.assertEqual(self.ran[AGAIN]["agent"], "examiner")
        self.assertIn(f"its script on the fixed code: {RERUN_NOT_RUN} (exit 3", self.ran[AGAIN]["prompt"])

    def test_an_entry_without_a_blocking_finding_gets_no_second_look(self):
        order, _ = self.look()
        self.assertIn("audit-exam-L8", order)
        self.assertNotIn("audit-exam-L8-2", order)
        self.assertNotIn("audit-exam-L8", self.ran["exam-rerun-2"]["prompt"])
        self.plans = {}

    def test_no_blocking_finding_at_all_gives_no_rerun(self):
        order, _ = self.drive()
        self.assertFalse([s for s in order if s.startswith(("exam-rerun", "fix-plan")) or s.endswith("-2")], order)

    def test_a_scenario_the_first_look_could_not_run_is_asked_again(self):
        first = report("partly met", FAULT, word="FIXES", unchecked=["the phone: no device"])
        self.drive({LOOK: [first]})
        self.assertIn("could not check these: (1) the phone: no device", self.ran[AGAIN]["prompt"])


class DropTest(unittest.TestCase):
    def test_a_finding_the_plan_dropped_as_wrong_is_judged_by_the_examiner(self):
        d = tracked_mkdtemp()
        stage = Path(d, ".work", "s")
        (stage / "feedback").mkdir(parents=True)
        (stage / "feedback" / "entries.md").write_text(L7 + "\n", encoding="utf-8")
        (stage / "audits").mkdir()
        (stage / "audits" / f"{LOOK}.md").write_text(report("partly met", FAULT, word="FIXES"), encoding="utf-8")
        (stage / "audits" / "exam-rerun-L7.json").write_text(json.dumps({"head": "", "findings": {"E1": {"state": RERUN_THERE, "said": "FAULT: x"}}}), "utf-8")
        a = argparse.Namespace(dir=d, stage="s")
        row = {"id": "E1", "audit": LOOK, "severity": "high", "place": "", "text": "x"}
        drop = {"ev": "report", "task": "fix-plan-1", "findings_dropped": [{"id": f"{LOOK}/E1", "reason": "the base does it too"}]}
        for evs, agent in (([], "script"), ([drop], "examiner")):
            with self.subTest(agent):
                found = exam_again.second_step(a, project(d), evs, LOOK, [row], "why")
                self.assertEqual(found["agent"], agent)
        self.assertIn("the fix plan left it out as wrong: the base does it too", found["prompt"])


class FixDiffTest(unittest.TestCase):
    """The diff of a fix round with two entries, in a real repo."""

    def git(self, *args):
        done = subprocess.run(["git", "-C", self.d, "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True, text=True)
        return done.stdout.strip()

    def commit(self, **files):
        for name, text in files.items():
            Path(self.d, f"{name}.txt").write_text(text, encoding="utf-8")
        self.git("add", "-A", "--", "*.txt")
        self.git("commit", "-qm", "x")
        return self.git("rev-parse", "HEAD")

    def setUp(self):
        self.d = tracked_mkdtemp()
        self.git("init", "-q", "-b", "stage/s")
        self.commit(a="1\n")
        self.head = self.commit(stage="what the first look judged\n")
        self.stage = Path(self.d, ".work", "s")
        for name in ("feedback", "audits"):
            (self.stage / name).mkdir(parents=True)
        (self.stage / "feedback" / "entries.md").write_text(f"{L7}\n{L8}\n", encoding="utf-8")
        (self.stage / "TASKS.md").write_text("".join(f"- task-{n} t - review: task\n" for n in (1, 2, 3, 4)).join(("## Tasks\n", "\n")), encoding="utf-8")
        for tid, entry in (("task-2", "L7"), ("task-3", "L8"), ("task-4", "")):
            head = f"Entry: {entry}\n" if entry else ""
            (self.stage / f"{tid}.md").write_text(f"# {tid}: t\nOrigin: fix-plan\n{head}\nDone: {tid} holds\n", encoding="utf-8")
        text = report("partly met", FAULT, word="FIXES").replace("abcdef1", self.head[:12])
        (self.stage / "audits" / f"{LOOK}.md").write_text(text, encoding="utf-8")
        self.commit(mine="fix of L7\n", both="both\n", other="fix of L8\n", sweep="a note\n")
        record = {"tasks": {"task-2": ["mine.txt", "both.txt"], "task-3": ["other.txt", "both.txt"], "task-4": ["sweep.txt", "other.txt"]}, "green": {}}
        (self.stage / merged_tests.MERGED_FILES_LOG).write_text(json.dumps(record), encoding="utf-8")
        self.evs = [{"ev": "dispatch", "id": "a1", "task": "fix-plan-1", "role": "architect", "known": ["task-1"]}]
        self.a = argparse.Namespace(dir=self.d, stage="s")
        self.cfg = {**project(self.d), "branch_work": "stage/s"}

    def diff(self):
        with mock.patch.object(exam_again, "stage_work_branch", return_value="stage/s"):
            return exam_again.fix_diff(self.a, self.cfg, "L7", self.evs, str(self.stage / "audits" / f"{LOOK}.md"))

    def test_it_starts_at_the_first_look_and_leaves_out_what_only_the_other_entry_changed(self):
        text = self.diff()
        for name in ("mine.txt", "both.txt", "sweep.txt"):
            self.assertIn(f"+++ b/{name}", text)
        for name in ("other.txt", "stage.txt", "a.txt"):
            self.assertNotIn(name, text)

    def test_the_brief_holds_the_diff_or_names_its_file(self):
        path = self.stage / "audits" / "exam-fix-L7.diff"
        with mock.patch.object(exam_again, "run", return_value=Shown(RERUN_NOT_RUN, "x")), mock.patch.object(exam_again, "fix_diff", return_value="+ a line"):
            exam_again.record(self.a, self.cfg, LOOK, self.evs)
        row = {"id": "E1", "audit": LOOK, "severity": "high", "place": "", "text": "x"}
        prompt = exam_again.prompt(self.a, self.cfg, self.evs, LOOK, [row], {})
        self.assertIn("```diff\n+ a line\n```", prompt)
        self.assertIn("- task-2: task-2 holds", prompt)
        self.assertNotIn("task-3 holds", prompt)
        path.write_text("x" * 40000, encoding="utf-8")
        self.assertIn(f"is in the file {path} (40000 characters)", exam_again.prompt(self.a, self.cfg, self.evs, LOOK, [row], {}))
        path.write_text("", encoding="utf-8")
        self.assertIn("could not be made", exam_again.prompt(self.a, self.cfg, self.evs, LOOK, [row], {}))


if __name__ == "__main__":
    unittest.main()
