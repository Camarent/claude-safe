"""A fix plan answers every audit that asked for fixes: a report no fix task names sends the plan back, and a re-audit keeps an unfixed finding open."""

import argparse
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_format, fix_cover, plan_start_gate, steps_fields
from tests.orch_harness import start_index_patch, stop_index_patch
from tests.support.entry_stage import FixRoundDrive

FIXES = "VERDICT: FIXES\n- S1 high (ran): a joint audit drops the security items\n"


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


def dispatch(task):
    return {"ev": "dispatch", "task": task, "id": task}


def said(task, verdict):
    return {"ev": "report", "task": task, "verdict": verdict}


class AskingTest(unittest.TestCase):
    def test_the_audits_whose_last_word_was_fixes_ask_and_examiners_do_not(self):
        evs = [said("audit-sec", "FIXES"), said("audit-arch", "FIXES"), said("audit-exam-L7", "FIXES"), said("audit-fresh", "CLEAN"), dispatch("fix-plan-1")]
        self.assertEqual(fix_cover.asking(evs, "fix-plan-1"), ["audit-sec", "audit-arch"])

    def test_a_later_clean_report_and_a_skip_take_the_ask_back(self):
        evs = [said("audit-sec", "FIXES"), said("audit-sec", "CLEAN"), said("audit-arch", "FIXES"), {"ev": "skip", "task": "audit-arch"}]
        self.assertEqual(fix_cover.asking([*evs, dispatch("fix-plan-1")], "fix-plan-1"), [])

    def test_the_second_round_answers_the_re_audits_only(self):
        evs = [said("audit-sec", "FIXES"), said("audit-arch", "FIXES"), dispatch("fix-plan-1"), dispatch("fix-plan-1")]
        evs += [said("audit-sec-2", "FIXES"), said("audit-arch-2", "CLEAN"), dispatch("fix-plan-2"), said("audit-sec-3", "FIXES")]
        self.assertEqual(fix_cover.asking(evs, "fix-plan-2"), ["audit-sec-2"])
        self.assertEqual(fix_cover.asking(evs, "fix-plan-1"), ["audit-sec", "audit-arch"])

    def test_an_audit_skipped_after_the_plan_ran_asks_no_more_until_it_is_run_again(self):
        evs = [said("audit-sec", "FIXES"), said("audit-arch", "FIXES"), dispatch("fix-plan-1"), {"ev": "skip", "task": "audit-sec"}]
        self.assertEqual(fix_cover.asking(evs, "fix-plan-1"), ["audit-arch"])
        self.assertEqual(fix_cover.asking([*evs, {"ev": "retry", "task": "audit-sec"}], "fix-plan-1"), ["audit-sec", "audit-arch"])

    def test_the_opus_rerun_of_an_audit_asks_under_the_name_of_the_audit_and_its_skip_counts(self):
        evs = [said("audit-sec", "ESCALATE"), said("audit-sec-opus", "FIXES")]
        self.assertEqual(fix_cover.asking([*evs, dispatch("fix-plan-1")], "fix-plan-1"), ["audit-sec"])
        self.assertEqual(fix_cover.asking([*evs, {"ev": "skip", "task": "audit-sec"}, dispatch("fix-plan-1")], "fix-plan-1"), [])

    def test_a_fix_plan_for_a_red_test_answers_no_audit(self):
        evs = [said("audit-sec", "FIXES"), dispatch("fix-plan-test"), dispatch("fix-plan-pr-1")]
        self.assertEqual(fix_cover.asking(evs, "fix-plan-test"), [])
        self.assertEqual(fix_cover.asking(evs, "fix-plan-pr-1"), [])


class CoverProblemsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.stage = os.path.join(self.root, ".work", "f")
        os.makedirs(self.stage)
        self.setting()
        self.evs = [said("audit-sec", "FIXES"), said("audit-arch", "FIXES"), dispatch("fix-plan-1")]

    def setting(self, **values):
        Path(self.root, "pipeline.json").write_text(json.dumps(values), encoding="utf-8")

    def problems(self, *heads, step="fix-plan-1"):
        texts = {f"task-{i}": f"# task-{i}: fix\n{head}\nTest: x\nDone: y\n" for i, head in enumerate(heads, 2)}
        return fix_cover.cover_problems(self.stage, self.evs, step, texts)

    def test_a_plan_of_the_nits_of_one_audit_leaves_the_other_unanswered(self):
        (problem,) = self.problems("Answers: audit-arch", "Answers: audit-arch")
        self.assertTrue(problem.startswith("fix-cover: audit-sec said FIXES"), problem)
        self.assertIn("`Answers: audit-sec`", problem)

    def test_a_task_without_the_header_answers_nothing(self):
        self.assertEqual(len(self.problems("")), 2)

    def test_one_task_may_answer_two_audits_and_each_task_one(self):
        self.assertEqual(self.problems("Answers: audit-sec, audit-arch"), [])
        self.assertEqual(self.problems("Answers: audit-sec", "Answers: `audit-arch`"), [])

    def test_the_first_report_name_answers_its_re_audit_and_no_other_audit(self):
        self.evs += [said("audit-sec-2", "FIXES"), said("audit-arch-2", "FIXES"), dispatch("fix-plan-2")]
        (problem,) = self.problems("Answers: audit-sec", step="fix-plan-2")
        self.assertIn("audit-arch-2 said FIXES", problem)

    def test_a_plan_drops_an_audit_only_with_a_written_reason(self):
        self.assertEqual(self.problems("Answers: audit-arch\nDropped: audit-sec - the path is never read from input"), [])
        self.assertEqual(self.problems("Answers: audit-arch\nDropped: `audit-sec`: the path is never read from input"), [])
        for head in ("Dropped: audit-sec", "Dropped: audit-sec -", "Dropped: audit-sec - <reason>", "Dropped: audit-ux - wrong"):
            with self.subTest(head=head):
                self.assertEqual(len(self.problems(f"Answers: audit-arch\n{head}")), 1)
        self.assertIn("`Dropped: <audit step> - <reason>`", fix_cover.cover_clause(self.root, ["audit-sec"]))

    def test_only_a_plan_whose_brief_asked_for_the_header_is_judged(self):
        Path(self.stage, "TASKS.md").write_text("# s\n\n## Tasks\n- task-1 a - review: task\n- task-2 b - review: task\n", encoding="utf-8")
        Path(self.stage, "task-2.md").write_text("# task-2: b\nTest: x\nDone: y\n", encoding="utf-8")
        for prompt, count in ((fix_cover.cover_clause(self.root, ["audit-sec"]), 1), ("a brief of an older version", 0)):
            d = {"task": "fix-plan-1", "id": "a1", "role": "architect", "prompt": prompt}
            fields = {**steps_fields.fix_round_fields(self.stage, [], d), "known": ["task-1"]}
            evs = [said("audit-sec", "FIXES"), {**dispatch("fix-plan-1"), **fields}]
            with self.subTest(prompt=prompt[:20]):
                self.assertEqual(len(plan_start_gate.fix_round_problems(self.stage, evs, "fix-plan-1")), count)

    def test_a_round_that_added_no_task_and_the_setting_off_give_no_problem(self):
        self.assertEqual(self.problems(), [])
        self.setting(fix_cover_check=False)
        self.assertEqual(self.problems(""), [])
        self.assertEqual(fix_cover.cover_clause(self.root, ["audit-sec"]), "")

    def test_the_brief_names_the_header_and_the_audits_but_not_for_examiners_alone(self):
        clause = fix_cover.cover_clause(self.root, ["audit-sec", "audit-exam-L7", "audit-arch"])
        self.assertIn("`Answers: audit-sec, audit-arch`", clause)
        self.assertNotIn("audit-exam-L7", clause)
        self.assertIn("not only its nits", clause)
        self.assertEqual(fix_cover.cover_clause(self.root, ["audit-exam-L7"]), "")
        self.assertNotIn("two as", fix_cover.cover_clause(self.root, ["audit-sec"]))


class FixCoverStageTest(FixRoundDrive, unittest.TestCase):
    """The stage of the medium rerun of 2026-12-31: an audit said FIXES for a high finding, and the fix plan held other work only."""

    def plain_answer(self, d):
        self.briefs = {**getattr(self, "briefs", {}), d["agent"]: d["prompt"]}
        return super().plain_answer(d)

    def test_a_plan_that_answers_no_audit_is_written_again_before_its_task_is_built(self):
        self.plans = {"fix-plan-1": [("task-3", "tidy a name", ""), ("task-3", "keep the security items", "Answers: audit-arch")]}
        order, message = self.drive({"audit-arch": [FIXES]})
        first = order.index("fix-plan-1")
        self.assertEqual(order[first : first + 3], ["fix-plan-1", "fix-plan-1", "task-3"], message)
        log = Path(self.d, ".work/s/orch.jsonl").read_text(encoding="utf-8")
        self.assertIn("fix-cover: audit-arch said FIXES", log)
        self.assertIn("`Answers: audit-arch`", self.briefs["architect"])

    def test_a_plan_that_still_answers_no_audit_asks_the_lead_and_builds_nothing(self):
        self.plans = {"fix-plan-1": [("task-3", "tidy a name", ""), ("task-3", "tidy another name", "")]}
        order, message = self.drive({"audit-arch": [FIXES]})
        self.assertEqual(order[-1], "ask_main")
        self.assertNotIn("task-3", order)
        self.assertIn("fix-cover: audit-arch", message)

    def test_a_plan_that_names_the_audit_runs_once(self):
        self.plans = {"fix-plan-1": [("task-3", "keep the security items", "Answers: audit-arch")]}
        order, message = self.drive({"audit-arch": [FIXES]})
        self.assertEqual(order.count("fix-plan-1"), 1, message)
        self.assertIn("task-3", order)


class ReauditBriefTest(unittest.TestCase):
    def test_a_finding_the_fix_commits_did_not_fix_stays_open_in_a_re_audit(self):
        a = argparse.Namespace(dir="/nowhere", stage="s")
        with (
            mock.patch.object(audit_format, "fix_touched_files", return_value=["a.py"]),
            mock.patch.object(audit_format, "stage_work_branch", return_value="work"),
        ):
            clause = audit_format._reaudit_clause(a, {}, "audit-sec", "-2")
        self.assertIn("one the fix commits did not fix is still open, stays in the main section and still blocks, whether or not its file was touched", clause)
        self.assertIn("New findings in those touched files go in the main section", clause)
        self.assertNotIn(" Findings in those touched files", clause)
        self.assertEqual(audit_format._reaudit_clause(a, {}, "audit-sec", ""), "")


if __name__ == "__main__":
    unittest.main()
