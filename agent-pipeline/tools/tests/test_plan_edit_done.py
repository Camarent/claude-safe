"""`cs-plan edit-task --field done` replaces the whole Done block of task-N.md, not only its first line."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_files

TID = "task-1"
TAIL = "turns <= 30\nReply in 3 lines: files changed, test result, ESCALATE.\n"
TASK = f"Test: x\nDone: C1 first.\nC2 second.\n\nC3 third.\n{TAIL}"


class EditDone(unittest.TestCase):
    def test_every_old_done_line_is_replaced(self):
        out = plan_files.set_task_field(TASK, TID, "done", "C1 new.\nC2 new.")
        self.assertEqual(out, f"Test: x\nDone: C1 new.\nC2 new.\n{TAIL}")

    def test_a_backslash_in_the_value_is_kept(self):
        out = plan_files.set_task_field(TASK, TID, "done", r"the pattern \d+ matches")
        self.assertEqual(out, f"Test: x\nDone: the pattern \\d+ matches\n{TAIL}")

    def test_without_a_turns_line_only_the_done_line_is_replaced(self):
        out = plan_files.set_task_field("Done: old\nMode: a 755\n", TID, "done", "new")
        self.assertEqual(out, "Done: new\nMode: a 755\n")


if __name__ == "__main__":
    unittest.main()
