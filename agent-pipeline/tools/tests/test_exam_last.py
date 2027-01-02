"""A proved finding of an examiner: its fix task is written by script, a second look that still finds it gets one more task, and then the entry is met or not."""

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import testrun
from audit import merged_lines
from pipeline import backlog_finish, exam_again, exam_fix, exam_last, exam_rerun, merged_tests, plan_start_gate, webskip
from pipeline.backlog_file import BacklogStore
from pipeline.backlog_finish import settle_ids
from pipeline.backlog_message import LEFT
from pipeline.backlog_outcomes import outcomes
from pipeline.backlog_state import BatchState
from pipeline.configuration import project
from pipeline.configuration.entry_flow import UNEXAMINED_KEY
from pipeline.configuration.exam_fixes import PROOF_NOT_RUN_EXIT
from pipeline.exam_tasks import EntryTask, Patch
from pipeline.util import read_jsonl
from tests.orch_harness import start_index_patch, stop_index_patch
from tests.support.entry_stage import FAULT, L7, L8, LOOK, PROVED, THERE, LookDrive, report, sha_of
from tests.support.tmpdirs import tracked_mkdtemp

MERGE = "then run `"  # the stage reached its merge message
AGAIN, LAST = f"{LOOK}-2", f"{LOOK}-3"
DIFF = "diff --git a/{0} b/{0}\n--- a/{0}\n+++ b/{0}\n@@ -1 +1 @@\n-x\n+y\n"


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


class RoundTest(LookDrive, unittest.TestCase):
    """The stage driven to its end. The file `broken` is the fault; HEALS names the step whose work removes it."""

    def setUp(self):
        super().setUp()
        self.heals = ""
        self.commits = {}
        self.changed = ["store.py", "tests/test_store.py"]
        (self.stage / "TASKS.md").write_text(
            "# s\n\nflags: no-docs no-index no-retro\nGraph: depends\n\n## Tasks\n- task-1 L8 a - review: task\n\n## Graph\n", encoding="utf-8"
        )
        (self.stage / "task-1.md").write_text("# task-1: L8 the total\nTest: x\nDone: y\n", encoding="utf-8")
        diff = mock.patch.object(exam_again, "_diff", side_effect=lambda *_: "".join(map(DIFF.format, self.changed)))  # the stage is no repo
        diff.start()
        self.addCleanup(diff.stop)
        Path(self.d, "broken").touch()

    def patch_of(self, task, name):
        folder = self.stage / "patches"
        folder.mkdir(exist_ok=True)
        (folder / f"{task}.patch").write_text(DIFF.format(name), encoding="utf-8")

    def answer(self, d, text):
        if self.step_of(d) == self.heals and d["agent"] == "dev":
            Path(self.d, "broken").unlink(missing_ok=True)
        got = super().answer(d, text)
        if act := self.commits.pop(self.step_of(d), None):
            self.head = "c1"
            act()
        return got

    def events(self):
        return read_jsonl(str(self.stage / "orch.jsonl"))

    def models(self, task):
        return [e["model"] for e in self.events() if e["ev"] == "dispatch" and e["task"] == task and e["role"] == "dev"]

    def test_a_script_plans_the_first_round_of_a_proved_finding(self):
        self.heals = "task-2"
        order, _ = self.look()
        plan = self.ran["fix-plan-1"]
        self.assertEqual((plan["agent"], order.count("fix-plan-1"), "fix-plan-exam" in order), ("script", 1, False))
        text = (self.stage / "task-2.md").read_text(encoding="utf-8")
        for line in ("Entry: L7", f"Answers: {LOOK}/E1", "Audit-fix: yes", "Origin: fix-plan"):
            self.assertIn(f"\n{line}\n", text)
        self.assertIn(FAULT["text"], text)
        self.assertEqual(plan_start_gate.fix_round_problems(str(self.stage), self.events(), "fix-plan-1"), [])
        self.assertEqual(self.ran[AGAIN]["agent"], "examiner")  # nobody has read the first fix yet
        self.assertEqual(self.models("task-2"), ["haiku"])

    def test_a_finding_without_a_proof_or_about_the_spec_keeps_the_architect(self):
        for finding in (FAULT, {**PROVED, "script_sha256": "0"}, {**PROVED, "kind": "spec"}):
            with self.subTest(finding):
                (self.stage / "audits").mkdir(exist_ok=True)
                (self.stage / "audits" / f"{LOOK}.md").write_text(report("partly met", finding, word="FIXES"), encoding="utf-8")
                row = {"id": "E1", "audit": LOOK, "severity": "high", "place": "", "text": "x"}
                self.assertFalse(exam_fix.all_proved(argparse.Namespace(dir=self.d, stage="s"), [row]))

    def test_the_extra_round_runs_on_the_same_ladder_and_ends_by_script(self):
        self.heals = "task-3"
        order, message = self.look()
        self.assertIn(MERGE, message)
        self.assertNotIn("NOT MET", message)
        self.assertEqual(self.ran[LAST]["agent"], "script")
        for before, after in ((AGAIN, "fix-plan-exam"), ("fix-plan-exam", "task-3"), ("task-3", "exam-rerun-3"), ("exam-rerun-3", LAST)):
            self.assertLess(order.index(before), order.index(after))
        self.assertEqual(self.event(AGAIN)["verdict"], "FIXES")
        self.assertEqual(self.event(LAST)["verdict"], "CLEAN")
        self.assertEqual((self.models("task-2"), self.models("task-3")), (["haiku"], ["haiku"]))
        text = (self.stage / "task-3.md").read_text(encoding="utf-8")
        self.assertIn("An earlier fix did not remove this fault", text)
        self.assertRegex(text, r"- task-2 on haiku: a\d+, then .*task-2\.patch")
        self.assertNotIn("An earlier fix", (self.stage / "task-2.md").read_text(encoding="utf-8"))
        self.assertEqual(webskip.unmet_of(self.events()), {})
        self.assertFalse([s for s in order if s.startswith("exam-s") and s.endswith("-3")])

    def test_a_fix_outside_the_files_of_the_finding_gets_an_examiner(self):
        self.heals = "task-3"
        self.changed = ["store.py", "other.py"]
        order, message = self.look()
        self.assertIn("exam-s1-3", order)
        self.assertEqual(self.ran[LAST]["agent"], "examiner")
        self.assertIn(MERGE, message)

    def test_a_fix_whose_diff_is_not_known_gets_an_examiner(self):
        self.heals, self.changed = "task-3", []
        order, _ = self.look()
        self.assertIn("exam-s1-3", order)
        self.assertEqual(self.ran[LAST]["agent"], "examiner")

    def commit_after(self, step, act):
        """Right after the report of STEP a commit lands on the stage branch: ACT is what it does to the fault."""
        self.head, self.commits = "c0", {step: act}
        head = mock.patch.object(exam_again, "_head", side_effect=lambda *_: self.head)
        head.start()
        self.addCleanup(head.stop)

    def test_a_fault_that_comes_back_before_landing_ends_the_entry_as_not_met_with_no_new_fix_round(self):
        self.heals = "task-2"
        self.patch_of("task-1", "total.py")
        self.patch_of("task-2", "store.py")
        self.commit_after(AGAIN, Path(self.d, "broken").touch)
        order, message = self.look()
        self.assertEqual(self.event(AGAIN)["verdict"], "CLEAN")
        self.assertEqual((self.event(LAST)["verdict"], self.ran[LAST]["agent"]), ("FIXES", "script"))
        self.assertIn(f"NOT MET: L7: E1 {FAULT['text']}", message)
        self.assertIn(MERGE, message)
        self.assertEqual([s for s in order if s.startswith("fix-plan")], ["fix-plan-1"])
        self.assertEqual((order.count("exam-late"), order.count("exam-late-2"), order.count(LAST)), (1, 1, 1))
        again, _ = self.drive()
        self.assertFalse([s for s in again if s.startswith(("exam-late", LOOK))])

    def test_commits_a_failed_last_resort_left_are_judged_before_landing(self):
        """The fixer gave up after the last look, and what it left on the branch removed the fault all the same."""
        self.patch_of("task-1", "total.py")
        self.patch_of("task-2", "store.py")
        self.commit_after(LAST, Path(self.d, "broken").unlink)
        order, message = self.look()
        self.assertEqual(order.count(LAST), 2)
        self.assertEqual(self.event(LAST)["verdict"], "CLEAN")
        self.assertNotIn("NOT MET", message)

    def test_a_branch_that_did_not_change_the_result_gets_no_other_look(self):
        self.heals = "task-2"
        self.commit_after(AGAIN, lambda: None)
        order, message = self.look()
        self.assertEqual((order.count("exam-late"), LAST in order, "exam-late-2" in order), (1, False, False))
        self.assertIn(MERGE, message)

    def test_an_entry_nobody_could_examine_is_no_met_one(self):
        self.assertFalse(exam_last._is_met({"verdict": "NOT-CHECKED", UNEXAMINED_KEY: "no device"}))
        self.assertTrue(exam_last._is_met({"verdict": "NOT-CHECKED", "unchecked": ["one case"]}))
        self.assertFalse(exam_last._is_met({"verdict": "FIXES"}))

    def test_still_there_it_lands_as_not_met_beside_a_met_entry(self):
        self.patch_of("task-1", "total.py")
        self.patch_of("task-2", "store.py")
        order, message = self.look()
        self.assertIn(MERGE, message)
        self.assertEqual((order.count("fix-plan-exam"), self.event(LAST)["verdict"]), (1, "FIXES"))
        self.assertIn(f"NOT MET: L7: E1 {FAULT['text']}", message)
        self.assertIn(f"NOT MET: L7: E1 {FAULT['text']}", webskip.skips(self.d, "s"))
        self.go("skip", "--step", "master-merged")
        order, message = self.drive()
        self.assertEqual(order[-1], "done")
        self.assertIn(f"NOT MET: L7: E1 {FAULT['text']}", message)
        self.assertEqual(list(webskip.unmet(str(self.stage))), ["L7"])

    def test_code_shared_with_another_entry_asks_the_lead(self):
        self.patch_of("task-1", "store.py")
        self.patch_of("task-2", "store.py")
        order, message = self.look()
        self.assertEqual(order[-1], "ask_main")
        self.assertIn("its code shares store.py with L8", message)
        self.go("skip", "--step", LAST)
        order, message = self.drive()
        self.assertIn(MERGE, message)
        self.assertEqual(list(webskip.unexamined(str(self.stage))), ["L7"])

    def test_no_other_met_entry_asks_the_lead(self):
        (self.stage / "feedback/entries.md").write_text(L7 + "\n", encoding="utf-8")
        self.patch_of("task-2", "store.py")
        order, message = self.look()
        self.assertEqual(order[-1], "ask_main")
        self.assertIn("no other entry of this stage is met", message)

    def test_a_task_that_ends_red_is_skipped_and_the_script_decides(self):
        self.patch_of("task-1", "total.py")
        self.patch_of("task-2", "store.py")
        red = self.stage / "task-3.md"
        real = self.plain_answer
        fail = "VERDICT: FAIL\nstore.py:1 still loses a row"
        self.plain_answer = lambda d: fail if self.step_of(d) == "task-3" and d["agent"] == "reviewer" else real(d)
        _, message = self.look()
        self.assertTrue(red.is_file())
        self.assertIn(MERGE, message)
        skip = next(e for e in self.events() if e["ev"] == "skip" and e["task"] == "task-3")
        self.assertIn("FAIL of reviewer", skip["note"])
        self.assertEqual(sorted(set(self.models("task-3"))), ["haiku", "sonnet"])
        self.assertIn("NOT MET: L7", message)

    def test_a_second_look_asked_for_again_after_the_round_gets_no_other_one(self):
        self.patch_of("task-1", "store.py")
        self.patch_of("task-2", "store.py")
        self.look()
        self.go("retry", "--step", AGAIN)
        order, message = self.drive()
        self.assertEqual(order[-1], "ask_main")
        self.assertNotIn("fix-plan-exam", order)
        self.assertIn(AGAIN, message)

    def test_an_unproved_finding_of_the_second_look_goes_to_the_lead(self):
        Path(self.d, "broken").unlink()
        new = report("partly met", {**FAULT, "id": "E7"}, word="FIXES", earlier=[{"id": "E1", "answer": "fixed", "reason": "ran"}])
        order, message = self.look(answers={AGAIN: [new]})
        self.assertEqual((order[-1], "fix-plan-exam" in order), ("ask_main", False))
        self.assertIn(AGAIN, message)

    def test_a_retry_of_the_last_look_runs_the_scripts_again(self):
        self.patch_of("task-1", "store.py")
        self.patch_of("task-2", "store.py")
        self.look()
        Path(self.d, "broken").unlink()
        self.go("retry", "--step", LAST)
        order, message = self.drive()
        self.assertEqual(order[:2], ["exam-rerun-3", LAST])
        self.assertIn(MERGE, message)

    def test_what_the_first_look_could_not_run_stays_open_through_a_script_met(self):
        self.heals = "task-3"
        self.drive({LOOK: [report("partly met", PROVED, word="FIXES", unchecked=["the phone: no device"])]})
        event = self.event(LAST)
        self.assertEqual((event["verdict"], event["unchecked"]), ("NOT-CHECKED", ["the phone: no device"]))


class PlanTest(unittest.TestCase):
    """The tasks a script writes for several findings."""

    def test_tasks_on_the_same_files_wait_for_each_other_and_a_second_run_adds_none(self):
        d = tracked_mkdtemp()
        stage = Path(d, ".work", "s")
        for name in ("feedback", "audits"):
            (stage / name).mkdir(parents=True)
        (stage / "feedback/entries.md").write_text(f"{L7}\n{L8}\n", encoding="utf-8")
        (stage / "TASKS.md").write_text("# s\nGraph: depends\n\n## Tasks\n- task-1 a - review: task\n\n## Graph\n", encoding="utf-8")
        (stage / "task-1.md").write_text("# task-1: a\n", encoding="utf-8")
        packs = {"L7": {"files": ["a.py", "b.py"]}, "L8": {"files": ["b.py", "c.py"]}}
        (stage / "audits/exam-packs.json").write_text(json.dumps({"entries": packs}), encoding="utf-8")
        texts = {"L7": {"E1": "a.py f: x", "E2": "it is slow"}, "L8": {"E1": "b.py g: y", "E3": "c.py h: z"}}
        asked = []
        for entry, found in texts.items():
            look = f"audit-exam-{entry}"
            rows = [{**FAULT, "id": name, "text": text} for name, text in found.items()]
            (stage / "audits" / f"{look}.md").write_text(report("partly met", *rows, word="FIXES"), encoding="utf-8")
            asked += [{"id": name, "audit": look, "severity": "high", "place": "", "text": text} for name, text in found.items()]
        event = {"ev": "dispatch", "id": "a1", "task": "fix-plan-1", "role": "script", "agent": "script", "known": ["task-1"], "findings_asked": asked}
        (stage / "orch.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")
        args = ["plan", "--dir", d, "--stage", "s", "--step", "fix-plan-1"]
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(exam_rerun.main(args), 0)
        self.assertEqual(out.getvalue().split(), ["VERDICT:", "DONE", "task-2", "task-3", "task-4", "task-5"])
        listed = (stage / "TASKS.md").read_text(encoding="utf-8")
        for tid, depends in (("task-3", "task-2"), ("task-4", "task-3"), ("task-5", "task-4")):
            self.assertRegex(listed, rf"(?m)^- {tid} .* - depends: {depends}$")
        self.assertIn("\nPredicted paths: a.py\n", (stage / "task-2.md").read_text(encoding="utf-8"))
        self.assertIn("\nPredicted paths: a.py, b.py\n", (stage / "task-3.md").read_text(encoding="utf-8"))  # it names no file: all of the entry
        with contextlib.redirect_stdout(io.StringIO()) as out:
            exam_rerun.main(args)
        self.assertEqual(out.getvalue().split(), ["VERDICT:", "DONE"])


class CheckTest(unittest.TestCase):
    """The Test line of such a task, in a job worktree of a real repo."""

    def git(self, *args):
        subprocess.run(["git", "-C", self.d, "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True)

    def setUp(self):
        self.d = tracked_mkdtemp()
        Path(self.d, "broken").write_text("x\n", encoding="utf-8")
        self.git("init", "-q", "-b", "stage/s")
        self.git("add", "broken")
        self.git("commit", "-qm", "x")
        self.stage = Path(self.d, ".work", "s")
        (self.stage / "exam/L7").mkdir(parents=True)
        (self.stage / "audits").mkdir()
        (self.stage / "exam/L7/E1.sh").write_text(THERE, encoding="utf-8")
        (self.stage / "audits" / f"{LOOK}.md").write_text(report("partly met", PROVED, word="FIXES"), encoding="utf-8")
        self.job = Path(self.d, ".work", "worktrees", "job")
        self.git("worktree", "add", "-q", "-b", "job", str(self.job))

    def check(self, cwd):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(cwd)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = exam_rerun.main(["check", "--dir", self.d, "--stage", "s", "--finding", "E1", LOOK])
        return code, out.getvalue()

    def test_it_judges_the_checkout_it_is_called_in(self):
        self.assertEqual(self.check(self.job)[0], 1)
        (self.job / "broken").unlink()
        self.assertEqual(self.check(self.job), (0, f"{LOOK} E1: fixed: GONE: 3 rows out\n"))
        self.assertEqual(self.check(self.d)[0], 1)

    def test_a_script_that_cannot_run_is_neither_red_nor_green(self):
        """It needs a file that only a build makes, and the job worktree has none."""
        script = "#!/bin/sh\n./build/tool\n"
        (self.stage / "exam/L7/E1.sh").write_text(script, encoding="utf-8")
        finding = {**PROVED, "script_sha256": sha_of(script)}
        (self.stage / "audits" / f"{LOOK}.md").write_text(report("partly met", finding, word="FIXES"), encoding="utf-8")
        code, said = self.check(self.job)
        self.assertEqual((code, "could not run" in said), (PROOF_NOT_RUN_EXIT, True), said)
        notes: list[str] = []
        line = exam_fix._check(argparse.Namespace(dir=self.d, stage="s"), LOOK, "E1")
        slots = testrun.slots_of("", project(self.d))
        self.assertIsNone(testrun._run_line(str(self.job), line, testrun._run_group, slots, notes))
        self.assertIn("could not run", " ".join(notes))
        other = f"sh -c 'exit {PROOF_NOT_RUN_EXIT}'"  # the same code of another command is red
        self.assertIsNotNone(testrun._run_line(str(self.job), other, testrun._run_group, slots))

    def test_the_lines_of_all_merged_tasks_leave_the_proof_scripts_to_the_late_step(self):
        proof = exam_fix._check(argparse.Namespace(dir=self.d, stage="s"), LOOK, "E1")
        for task, line in (("task-1", "touch ran-1"), ("task-2", proof)):
            (self.stage / f"{task}.md").write_text(f"# {task}: t\nTest: `{line}`\nDone: y\n", encoding="utf-8")
        with mock.patch.object(merged_tests, "merged_set", return_value=["task-1", "task-2"]):
            results, _ = merged_lines.run(self.d, "s", project(self.d), self.d)
        self.assertEqual([(c, rc) for c, rc, *_ in results], [("touch ran-1", 0)])
        self.assertTrue(Path(self.d, "ran-1").is_file())

    def test_what_a_script_prints_is_kept_without_secrets(self):
        key = "ghp_" + "a1B2" * 9
        script = f"#!/bin/sh\necho 'FAULT: {key}'\nexit 1\n"
        (self.stage / "exam/L7/E1.sh").write_text(script, encoding="utf-8")
        finding = {**PROVED, "script_sha256": sha_of(script)}
        (self.stage / "audits" / f"{LOOK}.md").write_text(report("partly met", finding, word="FIXES"), encoding="utf-8")
        code, said = self.check(self.job)
        self.assertEqual((code, "FAULT: " in said, key in said), (1, True, False))

    def test_a_changed_script_never_passes(self):
        (self.stage / "exam/L7/E1.sh").write_text("#!/bin/sh\necho 'GONE: x'\n", encoding="utf-8")
        code, said = self.check(self.job)
        self.assertEqual(code, PROOF_NOT_RUN_EXIT)
        self.assertIn("proof changed", said)


class BacklogTest(unittest.TestCase):
    """An entry that is not met stays in the backlog with its finding; the second batch that leaves it so blocks it."""

    def setUp(self):
        self.repo = Path(tracked_mkdtemp())
        self.store = BacklogStore(self.repo / "backlog.md", "demo")
        (self.repo / "backlog.md").write_text(f"{L7}\n{L8}\n", encoding="utf-8")

    def test_the_entry_keeps_its_own_words_and_only_the_newest_note(self):
        own = "the rows after the cut are gone; see `store.py`"
        (self.repo / "backlog.md").write_text(f"{L7.replace(' | from: demo', f' | detail: {own} | from: demo')}\n{L8}\n", encoding="utf-8")
        self.land("b1")
        (entry,) = self.store.entries()
        self.assertEqual((entry.detail, entry.blocked), (f"{own} NOT MET in b1: E1 3 rows / lost", None))
        self.land("b2")
        (entry,) = self.store.entries(include_blocked=True)
        self.assertEqual(entry.detail, f"{own} NOT MET in b2: E1 3 rows / lost")

    def test_not_met_goes_before_not_examined(self):
        """An entry with both stays open with its findings; the block of one nobody could examine would hide them."""
        with mock.patch.object(backlog_finish, "kept_open", return_value={"L7": "nobody could examine it"}):
            self.land("b1")
        (entry,) = self.store.entries()
        self.assertEqual((entry.id, entry.blocked), ("L7", None))

    def land(self, name):
        folder = self.repo / ".work" / name
        (folder / "feedback").mkdir(parents=True)
        (folder / "feedback/entries.md").write_text(f"{L7}\n{L8}\n", encoding="utf-8")
        events = [
            {"ev": "report", "id": "a1", "task": LAST, "verdict": "FIXES", "open_findings": [{"id": "E1", "audit": LOOK, "text": "3 rows | lost"}]},
            {"ev": "report", "id": "a2", "task": "audit-exam-L8", "verdict": "CLEAN"},
        ]
        (folder / "orch.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        batch = BatchState(batch=name, ids=("L7", "L8"), origins=(), titles=(), phase="synced", replans=0, retries=0, resumes=0, started="", note="")
        return folder, batch, settle_ids(self.store, batch, self.repo)

    def test_no_secret_of_a_finding_gets_out(self):
        key = "ghp_" + "a1B2" * 9
        evs = [{"ev": "report", "task": LAST, "verdict": "FIXES", "open_findings": [{"id": "E1", "text": f"it prints {key}"}]}]
        (line,) = webskip.unmet_lines(evs)
        self.assertIn("NOT MET: L7: E1 it prints", line)
        self.assertNotIn(key, line)

    def test_it_stays_open_with_the_finding_and_the_met_one_is_closed(self):
        folder, batch, finish = self.land("b1")
        self.assertEqual([e.id for e in self.store.entries()], ["L7"])
        self.assertEqual(self.store.entries()[0].detail, "NOT MET in b1: E1 3 rows / lost")
        settle_ids(self.store, batch, self.repo)  # a resume
        self.assertEqual([e.id for e in self.store.entries()], ["L7"])
        found = {o.entry.id: o for o in outcomes(folder, batch, finish)}
        self.assertEqual(found["L7"].status, LEFT)
        self.assertIn("NOT MET: L7: E1", found["L7"].reason)

    def test_a_second_batch_that_does_not_meet_it_blocks_it(self):
        self.land("b1")
        self.land("b2")
        self.assertEqual(self.store.entries(), [])
        (entry,) = self.store.entries(include_blocked=True)
        self.assertTrue((entry.blocked or "").startswith("NOT MET in b2: E1"))


class BlockerTest(unittest.TestCase):
    def test_a_task_of_no_known_entry_counts_as_another_one_but_an_audit_fix_does_not(self):
        def task(ref, text, *entries):
            return EntryTask(ref, "", text, (Patch("", "store.py", DIFF.format("store.py")),), (), (), frozenset(entries))

        a = argparse.Namespace(dir=tracked_mkdtemp(), stage="s")
        for other, want in ((task("task-2", "# t\n"), "task-2"), (task("task-2", "# t\nAudit-fix: yes\n"), ""), (task("task-2", "# t\n", "L7", "L8"), "L8")):
            with self.subTest(other), mock.patch.object(exam_last, "feature_tasks", return_value=[task("task-1", "# t\n", "L7"), other]):
                found = exam_last.blocker(a, project(a.dir), "L7", True)
                self.assertEqual(found, f"its code shares store.py with {want}" if want else "")

    def test_files_nobody_recorded_cannot_be_told_apart(self):
        a = argparse.Namespace(dir=tracked_mkdtemp(), stage="s")
        self.assertIn("not on record", exam_last.blocker(a, project(a.dir), "L7", True))


if __name__ == "__main__":
    unittest.main()
