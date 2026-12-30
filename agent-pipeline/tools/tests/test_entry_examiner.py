"""The examiner of a backlog entry: one step per entry in the last phase, a verdict a script takes from what was reproduced, one fix round, then the lead."""

import argparse
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_stale, examiner, limits
from pipeline.configuration import BACKLOG_NOTES_PATH, BLOCKED, CLEAN, FIXES, project
from tests.orch_harness import start_index_patch, stop_index_patch
from tests.support.entry_stage import FAULT, L7, L8, EntryStage, report


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


class JudgeTest(unittest.TestCase):
    def verdict(self, body, step="audit-exam-L7", word=CLEAN):
        return examiner.judge(step, body, word, "report line")

    def test_only_a_reproduced_new_high_or_medium_finding_inside_the_entry_blocks(self):
        self.assertEqual(self.verdict(report("partly met", FAULT)).verdict, FIXES)
        self.assertEqual(self.verdict(report("partly met", {**FAULT, "severity": "medium"})).verdict, FIXES)
        for change in ({"severity": "low"}, {"how": "read"}, {"scope": "other"}, {"new": False}):
            with self.subTest(change):
                self.assertEqual(self.verdict(report("met", {**FAULT, **change})).verdict, CLEAN)

    def test_a_field_in_other_case_still_blocks(self):
        for change in ({"severity": "High"}, {"how": "Ran"}, {"scope": "Entry"}, {"kind": "Code"}):
            with self.subTest(change):
                self.assertEqual(self.verdict(report("Partly met", {**FAULT, **change}), word=FIXES).verdict, FIXES)

    def test_a_field_that_is_missing_or_holds_another_word_is_no_proof(self):
        changes: tuple[dict, ...] = ({"how": "reproduced"}, {"scope": "L7"}, {"kind": "bug"}, {"new": "yes"}, *({key: None} for key in FAULT))
        for change in changes:
            finding = {key: value for key, value in {**FAULT, **change}.items() if value is not None}
            with self.subTest(change):
                found = self.verdict(report("met", finding))
                self.assertEqual((found.verdict, found.reason), (BLOCKED, examiner.EXAM_UNPROVEN_REASON))

    def test_a_fault_named_without_a_blocking_finding_is_no_verdict(self):
        read = {**FAULT, "how": "read"}
        for status, word in (("met", FIXES), ("partly met", FIXES), ("partly met", CLEAN), ("not met", CLEAN)):
            with self.subTest(status=status, word=word):
                self.assertEqual(self.verdict(report(status, read), word=word).reason, examiner.EXAM_UNPROVEN_REASON)

    def test_a_met_status_does_not_hide_a_blocking_finding(self):
        self.assertEqual(self.verdict(report("met", FAULT)).verdict, FIXES)

    def test_a_proved_finding_that_does_not_block_is_left_over(self):
        self.assertEqual(self.verdict(report("met", {**FAULT, "scope": "other"})).leftover, (FAULT["text"],))
        self.assertEqual(self.verdict(report("met", {**FAULT, "how": "read"})).leftover, ())

    def test_no_proof_is_no_verdict(self):
        for body in ("VERDICT: CLEAN\nall good\n", report("fine"), report("not met"), report("met", {"severity": "huge", "text": "x"}), report("met", "text")):
            with self.subTest(body):
                found = self.verdict(body)
                self.assertEqual((found.verdict, found.reason), (BLOCKED, examiner.EXAM_UNPROVEN_REASON))

    def test_an_examiner_that_could_not_run_the_code_stays_blocked(self):
        self.assertEqual(self.verdict("VERDICT: BLOCKED\nno python\n", word=BLOCKED).reason, "report line")

    def test_a_pairs_report_names_the_pairs_it_ran_or_a_fault(self):
        self.assertEqual(self.verdict(report("met"), "audit-exam-pairs").verdict, BLOCKED)
        self.assertEqual(self.verdict(report("met", pairs=["L7+L8: total after a cut: 3"]), "audit-exam-pairs").verdict, CLEAN)
        self.assertEqual(self.verdict(report("not met", FAULT), "audit-exam-pairs").verdict, FIXES)


class ExaminerStepTest(EntryStage, unittest.TestCase):
    def test_one_sonnet_examiner_per_entry_runs_beside_the_audits(self):
        steps = self.to_audits()
        self.assertEqual([k for k in steps if k.startswith("audit-exam")], ["audit-exam-L7", "audit-exam-L8"])
        self.assertIn("audit-arch", steps)
        d = steps["audit-exam-L7"]
        self.assertEqual((d["agent"], d["model"]), ("examiner", "sonnet"))
        self.assertIn(L7, d["prompt"])
        self.assertNotIn(L8, d["prompt"])

    def test_the_examiner_does_not_see_the_scenarios_of_the_card(self):
        card = Path(self.d, ".work/s/cards/L7.md")
        card.parent.mkdir()
        card.write_text("## Scenarios\n- a hidden case\n\n## Seams\n- report.py reads the rows\n", encoding="utf-8")
        prompt = self.to_audits()["audit-exam-L7"]["prompt"]
        self.assertIn("report.py reads the rows", prompt)
        self.assertNotIn("a hidden case", prompt)
        self.assertNotIn("cards/L7.md", prompt)

    def test_met_closes_the_audits(self):
        self.assertEqual(self.finish_audits(self.to_audits(), report("met"))["verdict"], CLEAN)
        self.assertNotIn("Split what is wrong into fix tasks", json.dumps(self.go("next")))

    def fix_round(self, body):
        """The L7 examiner answers BODY: one fix plan for L7 alone follows, and its fix task runs. -> the batch with the second look."""
        self.assertEqual(self.finish_audits(self.to_audits(), body)["verdict"], FIXES)
        ds = self.batch()
        self.assertEqual([(self.step_of(d), d["agent"]) for d in ds], [("fix-plan-1", "architect")])
        self.assertIn("audits/audit-exam-L7.md", ds[0]["prompt"])
        self.assertNotIn("audits/audit-exam-L8.md", ds[0]["prompt"])
        tasks = Path(self.d, ".work/s/TASKS.md")
        row = "- task-1 a - review: task\n"
        text = tasks.read_text(encoding="utf-8")
        tasks.write_text(text.replace(row, row + "- task-2 L7: keep the rows - review: task\n"), encoding="utf-8")
        fix = "# task-2: L7: keep the rows\nOrigin: fix-plan\nFault-class: a cut run drops its open row\nOther-sites: none - grep save over tools\n\nTest: x\nDone: y\n"
        Path(self.d, ".work/s/task-2.md").write_text(fix, encoding="utf-8")
        self.answer(ds[0], "VERDICT: DONE")
        ran: list[str] = []
        while True:
            ds = self.batch_agents()
            if ds[0]["agent"] == "examiner":
                self.assertIn("task-2", ran)
                return ds
            for d in ds:
                ran.append(self.step_of(d))
                self.answer(d, f"VERDICT: {'PASS' if d['agent'] in ('tester', 'reviewer') else 'DONE'}")

    def test_partly_met_opens_a_fix_round_and_a_second_fixes_goes_to_the_lead(self):
        again = self.fix_round(report("partly met", FAULT, word="FIXES"))
        self.assertEqual([self.step_of(d) for d in again], ["audit-exam-L7-2"])
        self.assertIn("second look", again[0]["prompt"])
        self.answer(again[0], report("partly met", FAULT, word="FIXES"))
        r = self.go("next")
        self.assertEqual(r["action"], "ask_main", r)
        self.assertIn("audit-exam-L7-2", r["message"])

    def test_not_met_opens_a_fix_round(self):
        self.fix_round(report("not met", FAULT, word="FIXES"))

    def test_not_met_without_proof_runs_once_more_then_asks_the_lead(self):
        self.assertTrue(self.finish_audits(self.to_audits(), report("not met", word="FIXES"))["retry"])
        again = self.batch()
        self.assertEqual([self.step_of(d) for d in again], ["audit-exam-L7"])
        self.assertIn("examination key", again[0]["prompt"].split("\n")[0])
        self.answer(again[0], report("not met", word="FIXES"))
        self.assertEqual(self.go("next")["action"], "ask_main")

    def test_the_second_report_of_a_step_replaces_the_first(self):
        self.finish_audits(self.to_audits(), "VERDICT: CLEAN\nno block\n")
        self.answer(self.batch()[0], report("not met", FAULT, word="FIXES"))
        self.assertIn(FAULT["text"], Path(self.d, ".work/s/audits/audit-exam-L7.md").read_text(encoding="utf-8"))

    def test_a_proved_finding_outside_the_entry_goes_to_the_backlog(self):
        self.finish_audits(self.to_audits(), report("met", {**FAULT, "scope": "other"}))
        self.assertIn(FAULT["text"], Path(self.d, BACKLOG_NOTES_PATH).read_text(encoding="utf-8"))

    def test_a_stage_that_landed_gets_no_examiner(self):
        a = argparse.Namespace(dir=self.d, stage="s")
        self.assertEqual(len(examiner.examiner_kinds(a, {"entry_examiner": True})), 2)
        Path(self.d, ".work/s/orch.jsonl").write_text(json.dumps({"ev": "skip", "task": "master-merged"}) + "\n", encoding="utf-8")
        self.assertEqual(examiner.examiner_kinds(a, {"entry_examiner": True}), [])

    def test_the_brief_names_the_repo_folder_and_the_budget(self):
        self.setting(repo="code")
        prompt = examiner.exam_prompt(argparse.Namespace(dir=self.d, stage="s"), {**project(self.d), "auditor_max_budget_usd": 1.5}, "audit-exam-L7", "")
        self.assertIn(f"{self.d}/code", prompt)
        self.assertIn("1.5 USD", prompt)

    def test_a_docs_entry_is_examined_by_checking_its_text(self):
        Path(self.d, ".work/s/feedback/entries.md").write_text(f"{L7}\n{L8.replace('[bug]', '[docs]')}\n", encoding="utf-8")
        a, cfg = argparse.Namespace(dir=self.d, stage="s"), project(self.d)
        self.assertIn("no reason for BLOCKED", examiner.exam_prompt(a, cfg, "audit-exam-L8", ""))
        self.assertNotIn("no reason for BLOCKED", examiner.exam_prompt(a, cfg, "audit-exam-L7", ""))

    def test_a_report_of_an_older_head_runs_again_before_the_fix_plan(self):
        self.flags("no-docs", "no-docs no-audit")
        steps = self.to_audits()
        with mock.patch.object(audit_stale.gitx, "try_text", return_value="f" * 40):
            self.finish_audits(steps, report("partly met", FAULT, word="FIXES"))
            again: list[str] = []
            while "audit-exam-L7" not in again:
                ds = self.batch()
                again += [self.step_of(d) for d in ds]
                self.assertNotIn("fix-plan-1", again)
                for d in ds:
                    if d["agent"] != "examiner":
                        self.answer(d, "VERDICT: DONE")

    def test_a_stage_without_audits_is_still_examined(self):
        self.flags("no-docs", "no-docs no-audit")
        self.assertEqual(sorted(self.to_audits()), ["audit-exam-L7", "audit-exam-L8"])

    def test_the_setting_turns_it_off(self):
        self.setting(entry_examiner=False)
        self.assertNotIn("audit-exam-L7", self.to_audits())

    def test_the_pairs_examiner_is_off_by_default_and_gets_all_entries(self):
        self.assertNotIn("audit-exam-pairs", self.to_audits())
        self.setting(entry_pairs_examiner=True)
        a = argparse.Namespace(dir=self.d, stage="s")
        cfg = {"entry_examiner": True, "entry_pairs_examiner": True, "branch_release": "master", "branch_work": "dev"}
        self.assertEqual(examiner.examiner_kinds(a, cfg)[-1], ("audit-exam-pairs", "examiner"))
        prompt = examiner.exam_prompt(a, cfg, "audit-exam-pairs", "")
        self.assertIn(L7, prompt)
        self.assertIn(L8, prompt)

    def test_the_examiners_add_to_the_dispatch_limit(self):
        with_entries = limits.heavy_limit(f"{self.d}/.work/s/TASKS.md")[0]
        Path(self.d, ".work/s/feedback/entries.md").unlink()
        self.assertEqual(with_entries - limits.heavy_limit(f"{self.d}/.work/s/TASKS.md")[0], 6)

    def test_a_middle_phase_has_no_examiner(self):
        for stage, count in (("s/phases/01-a", 0), ("s/phases/03-finish", 2)):
            with self.subTest(stage):
                self.assertEqual(len(examiner.examiner_kinds(argparse.Namespace(dir=self.d, stage=stage), {"entry_examiner": True})), count)


if __name__ == "__main__":
    unittest.main()
