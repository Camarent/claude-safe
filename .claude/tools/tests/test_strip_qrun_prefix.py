"""util.strip_qrun_prefix: one leading qrun prefix is removed, anything else is returned unchanged."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import util
from pipeline.configuration import QRUN_PREFIX


class StripQrunPrefixTest(unittest.TestCase):
    def test_leading_prefix_is_removed(self):
        self.assertEqual(util.strip_qrun_prefix(f"{QRUN_PREFIX}x"), "x")

    def test_leading_whitespace_before_prefix_is_ignored(self):
        self.assertEqual(util.strip_qrun_prefix(f"  {QRUN_PREFIX}x"), "x")

    def test_command_without_prefix_is_unchanged(self):
        self.assertEqual(util.strip_qrun_prefix("x"), "x")

    def test_prefix_mid_command_is_unchanged(self):
        cmd = f"a && {QRUN_PREFIX}x"
        self.assertEqual(util.strip_qrun_prefix(cmd), cmd)

    def test_only_one_prefix_is_removed(self):
        self.assertEqual(util.strip_qrun_prefix(f"{QRUN_PREFIX}{QRUN_PREFIX}x"), QRUN_PREFIX + "x")


if __name__ == "__main__":
    unittest.main()
