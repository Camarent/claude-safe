"""scopeguard: the files a job changed outside its task's predicted paths, by script (the scope list reads them)."""

import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import scopeguard

ALL = ("tests", "docs", "notes")


class UnplannedTest(unittest.TestCase):
    def test_outside_files_are_found_and_predicted_ones_are_not(self):
        got = scopeguard.unplanned(["core/a.py", "core/b.py", "src/widget.py", "src/widget/more.py"], ["src/widget.py", "src/widget"], "Goal: x", (), "docs")
        self.assertEqual(got, ["core/a.py", "core/b.py"])

    def test_a_file_named_in_the_task_text_is_justified(self):
        got = scopeguard.unplanned(["core/a.py", "core/b.py"], ["src/widget.py"], "also update core/a.py because it imports x", (), "docs")
        self.assertEqual(got, ["core/b.py"])

    def test_allowed_kinds(self):
        changed = ["tests/test_widget.py", "tests/test_other.py", "docs/guide.md", "README.md", ".notes/n.md", "core/a.py"]
        got = scopeguard.unplanned(changed, ["src/widget.py"], "Goal", ALL, "docs")
        self.assertEqual(got, ["tests/test_other.py", "core/a.py"])  # only the test tied to `widget` is allowed
        self.assertEqual(scopeguard.unplanned(["docs/g.md"], ["src/widget.py"], "Goal", (), "docs"), ["docs/g.md"])


if __name__ == "__main__":
    unittest.main()
