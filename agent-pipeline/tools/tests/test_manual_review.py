"""Acceptance reviewer for the MANUAL (`eyes:`) items: the brief, the verdict parse, and run() with a fake reviewer dispatch."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import review_guard_rules
from pipeline import acceptance, report_write
from pipeline import session as session_mod
from pipeline.configuration import (
    ACCEPTANCE_FILE,
    ACCEPTANCE_STEP,
    DONE,
    ENV_REPORT_FILE,
    ENV_SCRATCH_DIR,
    EV_RETRY,
    FAIL,
    ORCH_LOG,
    PASS_WITH_MANUAL,
    report_input_path,
)
from tests.support.acceptance import make_repo

PLAN = "# Plan: f\n\n## Acceptance checklist\n- cmd: `true` (exit 0)\n- eyes: button is blue\n- eyes: menu opens\n\n## Phases\n"
PASS_ALL = {1: "PASS", 2: "PASS"}


def ok_runner(cmd, cwd, timeout):
    return 0, "ok"


class BriefAndParseTest(unittest.TestCase):
    def test_brief_holds_diff_docs_and_the_verdict_format(self):
        brief = acceptance.manual_review_brief(["button is blue", "menu opens"], "feat/x", "main", ["README.md"])
        self.assertIn("git diff main...feat/x", brief)
        self.assertIn("`README.md`", brief)
        self.assertIn("PASS|FAIL|UNKNOWN", brief)
        self.assertIn("1. button is blue", brief)
        self.assertIn("2. menu opens", brief)

    def test_brief_holds_the_retry_note_and_says_unknown_is_for_the_lead(self):
        brief = acceptance.manual_review_brief(["button is blue"], "feat/x", "main", [], note="edit button.css:4 to blue")
        self.assertIn("edit button.css:4 to blue", brief)
        self.assertIn("human judgement", brief)
        self.assertIn("UNKNOWN does not fail", brief)

    def test_brief_says_a_redrawn_dom_re_find_is_no_test_retry(self):
        brief = acceptance.manual_review_brief(["menu opens"], "feat/x", "main", [])
        self.assertIn("re-find of a DOM node the app redraws", brief)
        self.assertIn("re-running a failed test or assertion is still a retry", brief)

    def test_brief_asks_for_the_answers_as_a_field_of_the_report(self):
        brief = acceptance.manual_review_brief(["menu opens"], "feat/x", "main", [])
        self.assertIn('"manual"', brief)

    def test_answers_come_from_the_report_the_tool_wrote_and_the_first_one_wins(self):
        rows = [{"item": 2, "answer": "FAIL", "evidence": "menu.js:3"}, {"item": 2, "answer": "PASS", "evidence": "x"}]
        report = report_write.task_report(json.dumps({"verdict": DONE, "manual": rows}))
        self.assertEqual(acceptance.manual_answers(report), {2: FAIL})
        self.assertEqual(acceptance.manual_answers("MANUAL 1: PASS - looks fine"), {})

    def test_the_tool_refuses_an_answer_that_is_no_answer(self):
        for row in ({"item": "1", "answer": "PASS", "evidence": "x"}, {"item": 1, "answer": "OK", "evidence": "x"}, {"item": 1, "answer": "PASS"}):
            with self.subTest(row=row), self.assertRaises(report_write.ReportError):
                report_write.task_report(json.dumps({"verdict": DONE, "manual": [row]}))


class ReviewFileTest(unittest.TestCase):
    def test_review_guard_lets_the_reviewer_write_the_review_file(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {ENV_SCRATCH_DIR: ""}):
            path = acceptance.review_file(d, "f/phases/05-finish")
            why = review_guard_rules.file_verdict("Write", {"file_path": path}, review_guard_rules.NO_WORKTREE)
        self.assertEqual(why, "")


class ClaudeReviewerTest(unittest.TestCase):
    def test_the_session_writes_the_review_file_with_the_report_command(self):
        seen: dict = {}

        def session(args, *_a, env_extra):
            seen.update(prompt=args[-1], env=env_extra)
            row = {"item": 1, "answer": "PASS", "evidence": "x"}
            Path(env_extra[ENV_REPORT_FILE]).write_text(report_write.task_report(json.dumps({"verdict": DONE, "manual": [row]})), encoding="utf-8")

        with tempfile.TemporaryDirectory() as d, mock.patch.object(session_mod, "session", session):
            self.assertEqual(acceptance.claude_reviewer(d, "f")("brief\n"), {1: "PASS"})
            self.assertEqual(seen["env"][ENV_REPORT_FILE], os.path.abspath(acceptance.review_file(d, "f")))
        self.assertEqual(seen["prompt"].count("`cs-report write`"), 1)
        self.assertIn(report_input_path(seen["env"][ENV_REPORT_FILE]), seen["prompt"])


class ReviewerRunTest(unittest.TestCase):
    def test_run_dispatches_the_reviewer_once_with_the_manual_items(self):
        d = make_repo(PLAN)
        briefs = []

        def reviewer(brief):
            briefs.append(brief)
            return PASS_ALL

        v, text = acceptance.run(d, "f", "f", ok_runner, reviewer)
        self.assertEqual(v, DONE)
        self.assertEqual(len(briefs), 1)
        self.assertIn("git diff", briefs[0])
        self.assertIn("1. button is blue", briefs[0])
        md = open(os.path.join(d, ".work", "f", ACCEPTANCE_FILE), encoding="utf-8").read()
        self.assertIn("- MANUAL 1: PASS: button is blue", md)
        self.assertIn("- MANUAL 2: PASS: menu opens", md)
        self.assertIn("2 MANUAL item(s)", text)

    def test_missing_verdict_blocks(self):
        d = make_repo(PLAN)
        v, _ = acceptance.run(d, "f", "f", ok_runner, lambda brief: {1: "PASS"})
        self.assertEqual(v, FAIL)
        md = open(os.path.join(d, ".work", "f", ACCEPTANCE_FILE), encoding="utf-8").read()
        self.assertIn("- MANUAL 2: MISSING: menu opens", md)

    def test_unknown_verdict_is_listed_for_the_lead_and_does_not_fail(self):
        d = make_repo(PLAN)
        v, text = acceptance.run(d, "f", "f", ok_runner, lambda brief: {1: "PASS", 2: "UNKNOWN"})
        self.assertEqual(v, PASS_WITH_MANUAL)
        md = open(os.path.join(d, ".work", "f", ACCEPTANCE_FILE), encoding="utf-8").read()
        self.assertIn("- MANUAL 2: UNKNOWN: menu opens", md)
        self.assertIn("- MANUAL 2: UNKNOWN: menu opens", text)

    def test_retry_note_of_the_acceptance_step_reaches_the_reviewer(self):
        d = make_repo(PLAN)
        log = os.path.join(d, ".work", "f", ORCH_LOG)
        with open(log, "w", encoding="utf-8") as f:
            f.write(json.dumps({"ev": EV_RETRY, "task": ACCEPTANCE_STEP, "note": "edit button.css:4 to blue"}) + "\n")
        briefs = []
        acceptance.run(d, "f", "f", ok_runner, lambda brief: briefs.append(brief) or PASS_ALL)
        self.assertIn("edit button.css:4 to blue", briefs[0])

    def test_fail_verdict_blocks_and_says_so(self):
        d = make_repo(PLAN)
        v, text = acceptance.run(d, "f", "f", ok_runner, lambda brief: {1: "PASS", 2: FAIL})
        self.assertEqual(v, FAIL)
        self.assertIn("1 of 2 MANUAL item(s) not PASS", text)

    def test_no_reviewer_keeps_the_items_for_the_lead(self):
        d = make_repo(PLAN)
        v, _ = acceptance.run(d, "f", "f", ok_runner)
        self.assertEqual(v, PASS_WITH_MANUAL)
        md = open(os.path.join(d, ".work", "f", ACCEPTANCE_FILE), encoding="utf-8").read()
        self.assertIn("- MANUAL: button is blue", md)
