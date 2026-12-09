"""plan_check_forbidden.check_all_forbidden: a task whose every Predicted path is forbidden by its own Done or Test lines is an error; a task with one allowed path is clean."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_forbidden
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"


class AllForbiddenTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.d = tracked_mkdtemp()

    def check(self, body):
        Path(self.d, TID + ".md").write_text(body, encoding="utf-8")
        return plan_check_forbidden.check_all_forbidden(self.d, TID, self.repo)

    def test_every_predicted_path_forbidden_is_error(self):
        probs = self.check(
            "Predicted paths: pkg/alpha.py, pkg/beta.py\n"
            "Done: C1: do not edit pkg/alpha.py or pkg/beta.py; the change lives elsewhere\n"
            "Test: python3 -m pytest\n"
        )
        self.assertEqual(len(probs), 1)
        self.assertIn(TID, probs[0])

    def test_one_allowed_predicted_path_is_clean(self):
        probs = self.check("Predicted paths: pkg/alpha.py, pkg/beta.py\nDone: C1: do not edit pkg/alpha.py; beta.py gains the check\nTest: python3 -m pytest\n")
        self.assertEqual(probs, [])

    def test_forbidden_on_test_line_counts(self):
        probs = self.check("Predicted paths: pkg/alpha.py\nDone: C1: alpha.py gains the check\nTest: do not run pkg/alpha.py tests; python3 -m pytest\n")
        self.assertEqual(len(probs), 1)

    def test_no_predicted_path_is_clean(self):
        probs = self.check("Done: C1: do not edit pkg/alpha.py\nTest: python3 -m pytest\n")
        self.assertEqual(probs, [])

    def test_no_negation_is_clean(self):
        probs = self.check("Predicted paths: pkg/alpha.py\nDone: C1: alpha.py gains the check\nTest: python3 -m pytest\n")
        self.assertEqual(probs, [])
