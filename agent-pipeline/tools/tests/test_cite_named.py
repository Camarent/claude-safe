"""named_msg checks a named path:sym cite: a missing file, a symbol the file lacks, and a passing cite."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cite_check
from tests.support.tmpdirs import tracked_mkdtemp


class NamedCite(unittest.TestCase):
    def setUp(self):
        self.worktree = tracked_mkdtemp()
        os.makedirs(os.path.join(self.worktree, "pkg"))
        with open(os.path.join(self.worktree, "pkg", "mod.py"), "w", encoding="utf-8") as f:
            f.write("def present_thing():\n    return 1\n")

    def test_missing_file_names_the_file(self):
        msg = cite_check.named_msg(self.worktree, "see pkg/gone.py:present_thing", "pkg/gone.py", "present_thing")
        self.assertIsNotNone(msg)
        self.assertIn("pkg/gone.py is missing", msg or "")

    def test_missing_symbol_names_the_symbol(self):
        msg = cite_check.named_msg(self.worktree, "see pkg/mod.py:absent_thing", "pkg/mod.py", "absent_thing")
        self.assertIsNotNone(msg)
        self.assertIn("absent_thing is not in pkg/mod.py", msg or "")

    def test_present_symbol_gives_no_problem(self):
        msg = cite_check.named_msg(self.worktree, "see pkg/mod.py:present_thing", "pkg/mod.py", "present_thing")
        self.assertIsNone(msg)


if __name__ == "__main__":
    unittest.main()
