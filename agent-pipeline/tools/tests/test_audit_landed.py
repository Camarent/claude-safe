"""Which audit sessions a stage starts, through the real driver steps on a stub stage in a real repo: the audit rounds after fixes, the auditors that
take part in them, and that none starts by itself after the merge while none that is due, or that the lead asks for, stays away."""

import contextlib
import io
import sys
import unittest
from pathlib import Path
from typing import ClassVar
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ops_steps
from pipeline import cli_plan, phases, pr_mode
from pipeline.audit_batch import SMALL_BATCH_KEY
from pipeline.configuration import CLEANUP_STEP, EV_AUDIT_SHAPE, LANDING_STEPS, SMALL_AUDIT_LINES_KEY, SMALL_BATCH_AUDIT_MAX_TASKS
from pipeline.util import read_jsonl
from tests.orch_harness import start_index_patch, stop_index_patch
from tests.support.entry_stage import FixRoundDrive, audit_report
from tests.support.gitrepo import git

NO_SHA = "abcdef1"  # of the stub reports; the reports of this stage name the head they judged
AUDITORS = ("arch-auditor", "sec-auditor")
MODELS = ("examiner", *AUDITORS)
RISKY_CODE = "text = read(path)\nwhere = os.path.join(a, b)\n"  # security-relevant: a big stage has a sec audit for it
PLAIN_CODE = "first\nsecond\n"
RISKY_CALLS = "check_permission(user)\nrun(cmd, shell=True)\n"
WRONG = audit_report("FIXES", ("A1", "wrong", "the total is lost"))


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


class AuditStage(FixRoundDrive):
    """Two entries, one task for both, and a change of 20 lines in store.py on the work branch."""

    LIMIT = 25
    TASKS = SMALL_BATCH_AUDIT_MAX_TASKS  # 0: no stage is small
    CODE = RISKY_CODE

    def setUp(self):
        super().setUp()
        git(self.d, "init", "-q", "-b", "master")
        Path(self.d, ".git/info/exclude").write_text(".work/\npipeline.local.json\nAUDIT.md\n", encoding="utf-8")
        self.commit("base.txt", "base\n")
        git(self.d, "checkout", "-q", "-b", "dev")
        self.commit("store.py", self.CODE + "".join(f"row {n}\n" for n in range(18)))
        self.setting(**{SMALL_AUDIT_LINES_KEY: self.LIMIT, SMALL_BATCH_KEY: self.TASKS})
        self.stage = Path(self.d, ".work/s")
        self.rows: list[tuple[str, str]] = []  # (agent, step) of every model session

    def commit(self, name, text):
        Path(self.d, name).write_text(text, encoding="utf-8")
        git(self.d, "add", name)
        git(self.d, "commit", "-qm", f"change {name}")

    def answer(self, d, text):
        text = text.replace(NO_SHA, git(self.d, "rev-parse", "--verify", "-q", "dev", check=False) or NO_SHA)
        step = self.step_of(d)
        if step == CLEANUP_STEP:
            ops_steps.cleanup(self.d, "s")
        if d["agent"] in MODELS:
            self.rows.append((d["agent"], step))
        return super().answer(d, text)

    def audits(self):
        return sorted(step for agent, step in self.rows if agent in AUDITORS)

    def to_merge(self, answers=None):
        """Drives the stage up to the merge the lead does by hand."""
        order, message = self.drive(answers)
        self.assertEqual(order[-1], "ask_main", message)
        self.assertIn("master-merged", message)

    def land(self):
        """The merge, with the branch gone, and the steps that follow up to the end of the stage: the cleanup deletes the task files. -> those steps."""
        git(self.d, "checkout", "-q", "master")
        git(self.d, "merge", "-q", "--squash", "dev")
        git(self.d, "commit", "-qm", "feat(s): all of it")
        git(self.d, "branch", "-D", "dev")
        self.go("skip", "--step", "master-merged")
        order, message = self.drive()
        self.assertIn(CLEANUP_STEP, order, message)
        self.assertEqual(list(self.stage.glob("task-*.md")), [])
        self.assertNotEqual(order[-1], "ask_main", message)
        return order


class SmallStageTest(AuditStage, unittest.TestCase):
    def test_one_combined_audit_also_for_a_security_change(self):
        self.to_merge()
        self.assertEqual(self.audits(), ["audit-arch"])
        (event,) = [e for e in read_jsonl(f"{self.stage}/orch.jsonl") if e.get("ev") == EV_AUDIT_SHAPE]
        self.assertEqual((event["small"], event["sec"], event["lines"]), (True, False, 20))

    def test_its_one_auditor_checks_the_fixes_in_every_round(self):
        again = WRONG.replace("the total is lost", "the total is still lost")
        self.plans = {
            "fix-plan-1": [("task-2", "total", "Answers: audit-arch/A1")],
            "fix-plan-2": [("task-3", "total", "Answers: audit-arch-2/A1")],
        }
        self.to_merge({"audit-arch": [WRONG], "audit-arch-2": [again]})
        self.assertEqual(self.audits(), ["audit-arch", "audit-arch-2", "audit-arch-3"])

    def test_it_keeps_its_one_auditor_when_the_fixes_pass_the_limit(self):
        self.plans = {"fix-plan-1": [("task-2", "total", "Answers: audit-arch/A1")]}
        add = self.add_task

        def added(*task):
            add(*task)
            self.commit("more.py", RISKY_CODE * 15)

        with mock.patch.object(self, "add_task", added):
            self.to_merge({"audit-arch": [WRONG]})
        self.assertEqual(self.audits(), ["audit-arch", "audit-arch-2"])


class LateStartTest(AuditStage, unittest.TestCase):
    def test_a_stage_that_grew_before_its_first_audit_is_measured_again(self):
        order, _ = self.drive({"tools-check": ["VERDICT: BLOCKED"]})
        self.assertEqual((order[-1], self.audits()), ("ask_main", []))
        for n in range(2, 12):
            self.add_task(f"task-{n}", "more", "")
        self.commit("more.py", RISKY_CODE * 1500)
        self.go("retry", "--step", "tools-check")
        self.to_merge()
        self.assertEqual(self.audits(), ["audit-arch", "audit-sec"])
        shapes = [(e["small"], e["tasks"]) for e in read_jsonl(f"{self.stage}/orch.jsonl") if e.get("ev") == EV_AUDIT_SHAPE]
        self.assertEqual(shapes, [(True, 1), (False, 11)])


class BigStageTest(AuditStage, unittest.TestCase):
    LIMIT = 19

    def test_a_smaller_fix_round_gets_only_the_audit_that_asked(self):
        self.plans = {"fix-plan-1": [("task-2", "total", "Answers: audit-sec/A1")]}
        self.to_merge({"audit-sec": [WRONG.replace("arch-auditor", "sec-auditor")]})
        self.assertEqual(self.audits(), ["audit-arch", "audit-sec", "audit-sec-2"])


class LandedTest(AuditStage, unittest.TestCase):
    """The stored sequence: a small first round, a fix round that adds tasks, the merge, then a cleanup that deletes the task files."""

    def test_no_audit_or_examiner_starts_after_the_merge(self):
        self.plans = {"fix-plan-1": [[(f"task-{n}", "fix", "Answers: audit-arch/A1") for n in range(2, 7)]]}
        self.to_merge({"audit-arch": [WRONG]})
        before = list(self.rows)
        after = self.land()
        self.assertEqual(self.rows, before, after)
        self.assertEqual([s for s in after if s.startswith(("audit", "exam", "fix-plan"))], [])

    def test_fix_tasks_of_a_red_final_test_start_no_audit_after_the_merge(self):
        self.plans = {"fix-plan-test": [[(f"task-{n}", "fix", "Origin: fix-plan\nAnswers: final-test/ALL") for n in range(2, 7)]]}
        self.to_merge({"final-test": ["VERDICT: FAIL"]})
        before = list(self.rows)
        self.land()
        self.assertEqual(self.rows, before)

    def test_an_audit_the_lead_asks_for_again_runs(self):
        self.to_merge()
        before = list(self.rows)
        self.land()
        self.go("retry", "--step", "audit-arch")
        self.drive()
        self.assertEqual(self.rows, [*before, ("arch-auditor", "audit-arch")])

    def test_a_final_test_that_turns_red_after_the_merge_opens_its_fix_round(self):
        self.to_merge()
        self.land()
        self.go("retry", "--step", "final-test")
        order, _ = self.drive({"final-test": ["VERDICT: FAIL"]})
        self.assertEqual(order[:3], ["final-test", "fix-plan-test", "final-test-2"])


class FlowStage(AuditStage):
    """A stage whose landing steps are those of one flow."""

    LIMIT = 19  # not small: two auditors
    FLOWS: ClassVar = {
        "lead": {},  # the lead merges by hand
        "direct": {"local_merge_active": True},
        "pull request": {"local_merge_active": True, "direct_flow": False, "pr_active": True},
    }

    def flow(self, name):
        for key, value in self.FLOWS[name].items():
            self.patch(pr_mode, key, value)
        self.patch(phases, "_has_nested", name == "pull request")

    def patch(self, target, name, value):
        patch = mock.patch.object(target, name, return_value=value)
        patch.start()
        self.addCleanup(patch.stop)


class EarlySkipTest(FlowStage, unittest.TestCase):
    """The lead skips the merge step before the audits, as the runbook says for a project whose CI cannot run."""

    def setUp(self):
        super().setUp()
        self.skip_after = ""

    def answer(self, d, text):
        got = super().answer(d, text)
        if self.step_of(d) == self.skip_after:
            self.go("skip", "--step", "master-merged")
        return got

    def check(self, flow):
        self.flow(flow)
        self.skip_after = "final-test"
        order, message = self.drive()
        self.assertEqual(self.audits(), ["audit-arch", "audit-sec"], (order, message))

    def check_after_fixes(self, flow):
        self.flow(flow)
        self.plans = {"fix-plan-1": [("task-2", "total", "Answers: audit-sec/A1")]}
        self.skip_after = "plan-vs-changes-2"  # the step between the fix tasks and the second audit
        order, message = self.drive({"audit-sec": [WRONG.replace("arch-auditor", "sec-auditor")]})
        self.assertEqual(self.audits(), ["audit-arch", "audit-sec", "audit-sec-2"], (order, message))

    def test_where_the_lead_merges(self):
        self.check("lead")

    def test_in_the_direct_flow(self):
        self.check("direct")

    def test_with_a_pull_request(self):
        self.check("pull request")

    def test_after_fix_tasks_where_the_lead_merges(self):
        self.check_after_fixes("lead")

    def test_after_fix_tasks_in_the_direct_flow(self):
        self.check_after_fixes("direct")

    def test_after_fix_tasks_with_a_pull_request(self):
        self.check_after_fixes("pull request")


class BlockedMergeTest(FlowStage, unittest.TestCase):
    """`local-merge` is done and `master-merged` says that the stage did not land: an audit the lead asks for again runs."""

    def check(self, flow):
        self.flow(flow)
        order, message = self.drive({"master-merged": ["VERDICT: BLOCKED"]})
        self.assertEqual([s for s in order if s in LANDING_STEPS], list(LANDING_STEPS), message)
        before = self.audits()
        self.commit("more.py", RISKY_CODE)
        self.go("retry", "--step", "audit-arch")
        self.drive()
        self.assertEqual(self.audits(), sorted([*before, "audit-arch"]))

    def test_in_the_direct_flow(self):
        self.check("direct")

    def test_with_a_pull_request(self):
        self.check("pull request")


class NewWorkStage(AuditStage):
    """A stage whose log goes on with new planned tasks after its audits."""

    CODE = PLAIN_CODE
    SKIPPED = False  # the lead skips the audit of the first round

    def plan(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
            code = cli_plan.main([*args, "--dir", self.d])
        self.assertEqual(code, 0, out.getvalue())

    def first_round(self):
        if self.SKIPPED:
            self.drive({"audit-arch": ["VERDICT: BLOCKED"]})
            self.go("skip", "--step", "audit-arch")
        self.to_merge()
        self.rows = []

    def new_work(self, init=True, numbers=range(2, 9), text=RISKY_CALLS * 1500, documents=()):
        """The planned tasks NUMBERS and their change TEXT, after a new `stage-init` with INIT. DOCUMENTS: those that change a document only.
        -> the audits they get."""
        if init:
            self.plan("stage-init", "--stage", "s", "--goal", "g", "--flags", "no-docs no-index no-retro", "--archive")
            self.assertEqual(list(Path(self.d, ".work").glob("s-*")), [])  # its cleanup did not run: the folder and the log stay
        for n in numbers:
            if init:
                self.plan("task", "--stage", "s", "--id", str(n), "--title", f"new {n}", "--paths", f"n{n}.py", "--test", "true", "--done", "y")
            else:
                self.add_task(f"task-{n}", "new", "")
        for n in documents:
            (self.stage / "patches").mkdir(exist_ok=True)
            change = f"diff --git a/d{n}.md b/d{n}.md\n--- a/d{n}.md\n+++ b/d{n}.md\n@@ -0,0 +1 @@\n+a\n"
            (self.stage / f"patches/task-{n}.patch").write_text(change, encoding="utf-8")
            self.commit(f"d{n}.md", "a\n")
        self.commit("new.py", text)
        self.to_merge()
        return self.audits()


class NewWorkTest(NewWorkStage, unittest.TestCase):
    """New planned tasks are judged like the work of a new stage, not by the old record."""

    def test_a_small_stage_planned_again(self):
        self.first_round()
        self.assertEqual(self.new_work(), ["audit-sec"])

    def test_a_big_stage_without_security_planned_again(self):
        self.setting(**{SMALL_BATCH_KEY: 0})
        self.first_round()
        self.assertEqual(self.new_work(), ["audit-sec"])

    def test_tasks_added_without_a_new_plan(self):
        self.first_round()
        self.assertEqual(self.new_work(init=False), ["audit-sec"])

    def test_tasks_added_after_the_lead_skipped_the_audit(self):
        self.SKIPPED = True
        self.first_round()
        self.assertEqual(self.new_work(init=False), ["audit-sec"])

    def test_an_audit_the_lead_asks_for_again_comes_with_the_security_audit(self):
        self.first_round()
        retried = []
        more = self.commit

        def commit(name, text):
            more(name, text)
            self.go("retry", "--step", "audit-arch")
            retried.append(name)

        with mock.patch.object(self, "commit", commit):
            self.assertEqual(self.new_work(), ["audit-arch", "audit-sec"])
        self.assertEqual(retried, ["new.py"])

    def test_the_new_work_starts_nothing_after_its_merge(self):
        self.first_round()
        self.new_work()
        before = list(self.rows)
        self.land()
        self.go("retry", "--step", "final-test")
        self.drive()
        self.assertEqual(self.rows, before)


class LittleNewWorkTest(NewWorkStage, unittest.TestCase):
    """New work within both limits is not small after an audit: `audit-arch` stands as done, so no combined audit would judge it."""

    LIMIT = 600
    FEW = RISKY_CALLS * 100

    def test_five_tasks_that_touch_security(self):
        self.first_round()
        self.assertEqual(self.new_work(numbers=range(2, 7), text=self.FEW), ["audit-sec"])

    def test_two_code_tasks_and_four_of_documents(self):
        self.first_round()
        self.assertEqual(self.new_work(numbers=range(2, 8), text=self.FEW, documents=range(4, 8)), ["audit-sec"])

    def test_after_a_first_round_that_was_not_small(self):
        for n in range(2, 9):
            self.add_task(f"task-{n}", "first", "")
        self.commit("plain.py", "row\n" * 280)
        self.first_round()
        self.assertEqual(self.new_work(numbers=range(9, 14), text=self.FEW), ["audit-sec"])

    def test_four_tasks_added_without_a_new_plan(self):
        self.first_round()
        self.assertEqual(self.new_work(init=False, numbers=range(2, 6), text=self.FEW), ["audit-sec"])

    def test_plain_code_needs_no_security_audit(self):
        self.first_round()
        self.assertEqual(self.new_work(numbers=range(2, 7), text="row\n" * 200), [])


class FewTasksManyLinesTest(AuditStage, unittest.TestCase):
    """Three tasks with more lines than the limit get two auditors, also when nothing in the lines touches security."""

    LIMIT, CODE = 600, PLAIN_CODE

    def check(self, files, answers=None, fixes=()):
        for n in (2, 3):
            self.add_task(f"task-{n}", "more", "")
        for name, lines in files.items():
            self.commit(name, "row\n" * lines)
        self.to_merge(answers)
        self.assertEqual(self.audits(), sorted(["audit-arch", "audit-sec", *fixes]))

    def test_plain_lines_and_a_fix_round(self):
        self.plans = {"fix-plan-1": [("task-4", "total", "Answers: audit-arch/A1")]}
        self.check({"plain.py": 700}, {"audit-arch": [WRONG]}, ["audit-arch-2"])

    def test_the_lines_of_tests_count(self):
        self.check({"code.py": 2, "test_code.py": 700})

    def test_a_new_module(self):
        self.check({"module.py": 768})


class GrowthTest(AuditStage, unittest.TestCase):
    """A stage that is not small and has no security audit: a fix round that touches security brings it, as in a stage that had it from the start."""

    TASKS, CODE = 0, PLAIN_CODE

    def test_the_security_audit_starts_with_the_round_that_needs_it(self):
        self.plans = {"fix-plan-1": [("task-2", "total", "Answers: audit-arch/A1")]}
        add = self.add_task

        def added(*task):
            add(*task)
            self.commit("more.py", RISKY_CODE * 400)

        with mock.patch.object(self, "add_task", added):
            self.to_merge({"audit-arch": [WRONG]})
        self.assertEqual(self.audits(), ["audit-arch", "audit-arch-2", "audit-sec"])
        before = list(self.rows)
        self.land()
        self.assertEqual(self.rows, before)


class BigLandedTest(AuditStage, unittest.TestCase):
    TASKS, CODE = 0, PLAIN_CODE

    def test_the_branch_that_is_gone_brings_back_no_sec_audit(self):
        self.to_merge()
        before = list(self.rows)
        self.assertEqual(self.audits(), ["audit-arch"])
        self.land()
        self.assertEqual(self.rows, before)


if __name__ == "__main__":
    unittest.main()
