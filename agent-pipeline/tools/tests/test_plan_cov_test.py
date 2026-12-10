"""plan_testcmd.check_cov_test: a task that asks for --cov must run its Test: line through scripts/dev.sh pytest (the `cov-test:` error)."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_testcmd
from pipeline.configuration import COV_TEST_PREFIX

TID = "task-1"  # one task id for every case; asserts use TID, not a literal


class CovTestTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.d = td.name

    def check(self, text):
        with open(os.path.join(self.d, TID + ".md"), "w", encoding="utf-8") as f:
            f.write(text)
        return plan_testcmd.check_cov_test(self.d, TID)

    def test_cov_in_task_text_with_bare_runner_is_an_error(self):
        out = self.check("Predicted paths: a.py\nTest: python3 ptest.py x.py\nDone: run --cov on the module\n")
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith(COV_TEST_PREFIX + " " + TID + ":"), out[0])

    def test_cov_xml_in_task_text_with_bare_runner_is_an_error(self):
        out = self.check("Predicted paths: a.py\nTest: scripts/dev.sh ptest x.py\nDone: write --cov-xml output\n")
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith(COV_TEST_PREFIX), out[0])

    def test_cov_in_task_text_with_dev_sh_pytest_passes(self):
        out = self.check("Predicted paths: a.py\nTest: scripts/dev.sh pytest -q x.py\nDone: run --cov on the module\n")
        self.assertEqual(out, [])

    def test_decoy_no_cov_in_task_text_passes_with_ptest_line(self):
        out = self.check("Predicted paths: a.py\nTest: scripts/dev.sh ptest x.py\nDone: the module imports\n")
        self.assertEqual(out, [])

    def test_cov_only_in_a_test_line_does_not_count(self):
        out = self.check("Predicted paths: a.py\nTest: python3 ptest.py --cov x.py\nDone: the module imports\n")
        self.assertEqual(out, [])


if __name__ == "__main__":
    unittest.main()
