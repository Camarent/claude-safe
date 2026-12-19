"""`cs-plan edit-task --field pinned` writes the `Pinned tests:` line of task-N.md: it replaces an existing line or follows the Predicted paths line, and the pinned tests count as listed, never as predicted files."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_files, plan_pins, plan_rules_gates
from pipeline.configuration import PINNED_TESTS_FIELD
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"  # one task id for every case; asserts use TID, not a literal
TEST_LINE = "tests/test_config.py"


class EditPinned(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.d = tracked_mkdtemp()
        git(self.repo, "init", "-q", "-b", "main")
        self.put("pipeline.json", "{}\n")
        self.put("src/engine.py", "x = 1\n")
        self.put("tests/test_config.py", "import json\nDATA = 'pipeline.json'\n")

    def put(self, rel, text):
        p = Path(self.repo, rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        git(self.repo, "add", rel)

    def edit(self, txt, value):
        return plan_files.set_task_field(txt, TID, "pinned", value)

    def test_the_field_is_built_from_the_pinned_tests_constant(self):
        self.assertEqual(plan_files.TASK_FIELDS["pinned"], PINNED_TESTS_FIELD + ": ")

    def test_a_missing_line_is_inserted_after_the_predicted_paths_line(self):
        out = self.edit("Predicted paths: src/engine.py\nTest: x\n", TEST_LINE)
        self.assertEqual(out, f"Predicted paths: src/engine.py\n{PINNED_TESTS_FIELD}: {TEST_LINE}\nTest: x\n")

    def test_an_existing_line_is_replaced(self):
        out = self.edit(f"Predicted paths: src/engine.py\n{PINNED_TESTS_FIELD}: tests/old.py\n", TEST_LINE)
        self.assertEqual(out, f"Predicted paths: src/engine.py\n{PINNED_TESTS_FIELD}: {TEST_LINE}\n")

    def test_an_edited_task_passes_the_pins_rule_and_the_pinned_tests_are_not_predicted_files(self):
        txt = self.edit("Predicted paths: pipeline.json\n", TEST_LINE)
        Path(self.d, TID + ".md").write_text(txt, encoding="utf-8")
        self.assertEqual(plan_pins.check_pinned_tests(self.d, TID, self.repo), [])
        self.assertEqual(plan_rules_gates.predicted_weight(txt), 1)


if __name__ == "__main__":
    unittest.main()
