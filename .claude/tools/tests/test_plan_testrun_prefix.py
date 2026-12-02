"""The temp-dir isolation proof skips the plan-testrun temp prefix and still reports any other new temp entry."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import PLAN_TESTRUN_TMP_PREFIX
from tests.support.tmpdirs import new_tmp_leaks

SUFFIXES = (".diff", ".md")


class PlanTestrunPrefixTest(unittest.TestCase):
    def setUp(self):
        self.before = set(os.listdir(tempfile.gettempdir()))

    def make_tmp_file(self, name):
        path = os.path.join(tempfile.gettempdir(), name)
        with open(path, "w", encoding="utf-8") as f:
            f.write("x")
        self.addCleanup(os.remove, path)

    def test_plan_testrun_entry_is_not_a_leak(self):
        self.make_tmp_file(PLAN_TESTRUN_TMP_PREFIX + "x.md")
        self.assertEqual(new_tmp_leaks(self.before, SUFFIXES, PLAN_TESTRUN_TMP_PREFIX), set())

    def test_other_prefix_is_still_a_leak(self):  # decoy: the skip must not hide every new entry
        self.make_tmp_file("other-x.md")
        self.assertEqual(new_tmp_leaks(self.before, SUFFIXES, PLAN_TESTRUN_TMP_PREFIX), {"other-x.md"})


if __name__ == "__main__":
    unittest.main()
