"""The task file has no Goal line equal to its title. Temp dirs only."""

import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_task, plan_derive, plan_files
from tests.support.tmpdirs import tracked_mkdtemp


class GoalLine(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp(prefix="synthetic-project-")
        self.task = os.path.join(self.d, "step-a.md")
        self.entry = {"id": "step-a", "title": "add the parser", "wave": 1}
        self.args = SimpleNamespace(test="pytest -q", pattern="", done="parser works", turns=20)

    def test_rendered_task_has_no_goal_line(self):
        text = plan_derive.render_task(self.entry, self.args, ["src/p.py"])
        self.assertNotIn("Goal:", text)
        self.assertIn("# step-a: add the parser\n", text)

    def test_title_edit_keeps_no_duplicate_goal(self):
        text = plan_derive.render_task(self.entry, self.args, ["src/p.py"])
        out = plan_files.set_task_field(text, "step-a", "title", "new name")
        self.assertIn("# step-a: new name\n", out)
        self.assertNotIn("Goal:", out)

    def test_different_goal_is_kept_and_read(self):
        text = "# step-a: add the parser\nGoal: fix 18 warnings in src/p.py\nDone: ok\n"
        with open(self.task, "w", encoding="utf-8") as f:
            f.write(text)
        self.assertEqual(plan_check_task.check_warning_count(self.d, "step-a"), [])
        with open(self.task, "w", encoding="utf-8") as f:
            f.write("# step-a: fix 30 warnings in src\nDone: ok\n")
        self.assertEqual(len(plan_check_task.check_warning_count(self.d, "step-a")), 1)

    def test_title_read_when_goal_absent(self):
        with open(self.task, "w", encoding="utf-8") as f:
            f.write("# step-a: fix 30 warnings in src\nDone: ok\n")
        self.assertEqual(len(plan_check_task.check_warning_count(self.d, "step-a")), 1)


if __name__ == "__main__":
    unittest.main()
