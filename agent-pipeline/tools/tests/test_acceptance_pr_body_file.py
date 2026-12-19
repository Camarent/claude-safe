"""Acceptance reviewer reads the full stage PR body from a file: the file holds the whole body and the brief names it."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import acceptance
from pipeline.configuration import ACCEPTANCE_FILE, DONE
from tests.support.acceptance import make_repo

PLAN = "# Plan: f\n\n## Acceptance checklist\n- cmd: `true` (exit 0)\n- eyes: button is blue\n\n## Phases\n"
PASS_ONE = "MANUAL 1: PASS - button.css:4\n"
LONG_BODY = "summary line of the stage\n" * 200  # 6000 characters: longer than a terminal view of a PR body


def ok_runner(cmd, cwd, timeout):
    return 0, "ok"


class PrBodyFileTest(unittest.TestCase):
    def test_file_holds_the_whole_body_and_the_brief_names_it(self):
        d = make_repo(PLAN)
        seen = {}

        def reviewer(brief):
            seen["brief"] = brief
            seen["body"] = open(acceptance.pr_body_file(d, "f"), encoding="utf-8").read()
            return PASS_ONE

        with mock.patch.object(acceptance.pr_body, "build", autospec=True, return_value=LONG_BODY):
            v, _ = acceptance.run(d, "f", "f", ok_runner, reviewer)
        self.assertEqual(v, DONE)
        self.assertEqual(seen["body"], LONG_BODY + "\n")
        self.assertIn(acceptance.pr_body_file(d, "f"), seen["brief"])
        self.assertIn("never `gh pr view`", seen["brief"])
        self.assertTrue(os.path.isfile(os.path.join(d, ".work", "f", ACCEPTANCE_FILE)))

    def test_no_reviewer_writes_no_body_file(self):
        d = make_repo(PLAN)
        with mock.patch.object(acceptance.pr_body, "build", autospec=True, return_value=LONG_BODY):
            acceptance.run(d, "f", "f", ok_runner)
        self.assertFalse(os.path.exists(acceptance.pr_body_file(d, "f")))

    def test_brief_without_body_file_names_no_file(self):
        brief = acceptance.manual_review_brief(["button is blue"], "feat/x", "main", [])
        self.assertNotIn("PR body", brief)


if __name__ == "__main__":
    unittest.main()
