"""A plan run with an ESCALATE: the strong model writes one decision record, Sonnet plans from it and does every plan fix (fake sessions, temp dir)."""

import argparse
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, plan_run
from pipeline.configuration import FEATURE_HANDOFF_FILE, PLAN_NOTES_FILE, PLAN_REVIEW_REPORT_FILE, TASKS_FILE
from tests.support.tmpdirs import tracked_mkdtemp


class DecisionRoute(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.folder = Path(self.d, ".work", "f")
        self.folder.mkdir(parents=True)
        Path(self.d, "goal").write_text("GOAL TEXT", encoding="utf-8")
        self.seen = []  # (model, prompt) of each architect session
        self.answers = []  # per architect session: (verdict, {file: text} it writes)

    def session(self, args, cwd, timeout=None, role=None, env_extra=None):
        prompt = next(x for x in args if "REQUEST:" in x or x.startswith("Review the plan"))
        if prompt.startswith("Review the plan"):
            (self.folder / PLAN_REVIEW_REPORT_FILE).write_text("VERDICT: DONE\n", encoding="utf-8")
            return {**dict.fromkeys(claude.SUMS, 0), "error": False, "result": "VERDICT: DONE"}
        self.seen.append((args[args.index("--model") + 1], prompt))
        verdict, files = self.answers.pop(0)
        for name, text in {plan_run.PLAN_REPORT_FILE: f"VERDICT: {verdict}\nbecause {verdict}\n", **files}.items():
            (self.folder / name).write_text(text, encoding="utf-8")
        return {**dict.fromkeys(claude.SUMS, 0), "error": False, "result": ""}

    def run_plan(self, answers, checks, model="sonnet"):
        self.answers = list(answers)
        a = argparse.Namespace(dir=self.d, feature="f", prompt_file=str(Path(self.d, "goal")), dry_run=False, model=model, usage="", session=self.session)
        with (
            mock.patch.object(plan_run, "code_context", return_value="PACKS"),
            mock.patch.object(plan_run, "check_now", side_effect=checks),
            mock.patch.object(plan_run, "testrun_problems", return_value=[]),
            mock.patch("builtins.print"),
        ):
            return plan_run.run(a)

    def models(self):
        return [model for model, _ in self.seen]

    def test_opus_decides_and_sonnet_writes_and_repairs(self):
        escalated = ("ESCALATE", {FEATURE_HANDOFF_FILE: "facts"})
        decided = ("DONE", {PLAN_NOTES_FILE: "1. use a lock file\n"})
        rc = self.run_plan([escalated, decided, ("DONE", {}), ("DONE", {})], [(2, ["bad"]), (2, []), (2, [])])
        self.assertEqual(rc, 0)
        self.assertEqual(self.models(), ["sonnet", "opus", "sonnet", "sonnet"])
        self.assertEqual((self.folder / PLAN_NOTES_FILE).read_text(encoding="utf-8"), "1. use a lock file\n")  # its report is not added
        decision, write = self.seen[1][1], self.seen[2][1]
        self.assertNotIn("PACKS", decision)  # the handoff holds the facts
        self.assertIn("PACKS", write)
        for part in ("DECISIONS only", "because ESCALATE", f".work/f/{FEATURE_HANDOFF_FILE}", f"Write .work/f/{PLAN_NOTES_FILE}", "GOAL TEXT"):
            self.assertIn(part, decision)
        self.assertNotIn("stage-init", decision)
        self.assertNotIn("DECISIONS only", write)
        self.assertIn(f".work/f/{PLAN_NOTES_FILE}: read it first and plan by it", write)
        self.assertIn("stage-init", write)

    def test_the_report_is_the_record_of_a_session_that_wrote_none(self):
        (self.folder / PLAN_NOTES_FILE).write_text("earlier\n", encoding="utf-8")
        self.run_plan([("ESCALATE", {}), ("DONE", {plan_run.PLAN_REPORT_FILE: "VERDICT: DONE\nuse a queue\n"}), ("DONE", {})], [(2, [])])
        notes = (self.folder / PLAN_NOTES_FILE).read_text(encoding="utf-8")
        self.assertTrue(notes.startswith("earlier\n"))
        self.assertIn("## Design decisions\nVERDICT: DONE\nuse a queue", notes)

    def test_a_second_escalation_starts_no_second_opus_session(self):
        rc = self.run_plan([("ESCALATE", {}), ("DONE", {}), ("ESCALATE", {}), ("ESCALATE", {})], [(0, ["no plan"]), (0, ["no plan"])])
        self.assertEqual(rc, 2)
        self.assertEqual(self.models(), ["sonnet", "opus", "sonnet", "sonnet"])

    def test_a_blocked_decision_stops_the_run(self):
        self.assertEqual(self.run_plan([("ESCALATE", {}), ("BLOCKED", {})], []), 2)
        self.assertEqual(self.models(), ["sonnet", "opus"])

    def test_model_opus_starts_with_the_decision(self):
        (self.folder / TASKS_FILE).write_text("draft", encoding="utf-8")
        answers = [("DONE", {PLAN_NOTES_FILE: "x"}), ("DONE", {}), ("DONE", {})]
        self.assertEqual(self.run_plan(answers, [(1, ["bad"]), (1, []), (1, [])], model="opus"), 0)
        self.assertEqual(self.models(), ["opus", "sonnet", "sonnet"])  # the plan fix too
        self.assertIn("No planner ran before you", self.seen[0][1])
        self.assertIn("PACKS", self.seen[0][1])
        self.assertIn("amend it, do not start again", self.seen[1][1])

    def test_a_plan_without_an_escalation_never_meets_opus(self):
        self.assertEqual(self.run_plan([("DONE", {}), ("DONE", {})], [(2, ["bad"]), (2, [])]), 0)
        self.assertEqual(self.models(), ["sonnet", "sonnet"])


if __name__ == "__main__":
    unittest.main()
