"""plan_check_network.check_network_need: a Type: code task whose Done or Test fetches a registry or docs site is a `network-need:` error; a research task and a URL in plain prose are clean."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_network
from pipeline.plan_problem import ERROR, Problem
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"
PREFIX = "network-need:"
DOCS = "https://docs.example.com/api"


class NetworkNeedTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.d = tracked_mkdtemp()

    def task(self, body):
        Path(self.d, TID + ".md").write_text(body, encoding="utf-8")
        return plan_check_network.check_network_need(self.d, TID, self.repo)

    def test_code_done_with_npm_view_is_error(self):
        probs = self.task("Type: code\nDone: C1: npm view left-pad version prints 1.3.0\n")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(PREFIX))
        self.assertEqual(Problem.parse(probs[0]).level, ERROR)

    def test_code_test_with_pip_index_is_error(self):
        probs = self.task("Type: code\nTest: pip index versions requests\n")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(PREFIX))

    def test_code_test_with_curl_of_https_url_is_error(self):
        probs = self.task(f"Type: code\nTest: curl -s {DOCS} | grep -q widget\n")
        self.assertEqual(len(probs), 1)
        self.assertIn(TID, probs[0])

    def test_research_task_with_curl_is_clean(self):
        probs = self.task(f"Type: research\nDone: C1: the docs say so\nTest: curl -s {DOCS}\n")
        self.assertEqual(probs, [])

    def test_missing_type_is_code_and_flagged(self):
        probs = self.task("Done: C1: npm view left-pad version prints 1.3.0\n")
        self.assertEqual(len(probs), 1)

    def test_url_in_plain_prose_is_clean(self):
        probs = self.task(f"Type: code\nGoal: background is at {DOCS}\nDone: C1: npm test passes\nTest: npm test\n")
        self.assertEqual(probs, [])

    def test_url_on_goal_line_with_curl_word_is_clean(self):
        probs = self.task(f"Type: code\nGoal: curl the docs at {DOCS} later\nDone: C1: pytest passes\n")
        self.assertEqual(probs, [])


if __name__ == "__main__":
    unittest.main()
