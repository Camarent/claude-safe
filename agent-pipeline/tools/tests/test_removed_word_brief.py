"""The dev brief of a task that takes a word or name out asks for the search that lists what is left in the changed files."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import briefs
from tests.support.tmpdirs import tracked_mkdtemp


class RemovedWordBrief(unittest.TestCase):
    def note(self, text):
        """-> the task-dependent notes of the dev brief for a task file with TEXT."""
        task = Path(tracked_mkdtemp(), "task-1.md")
        task.write_text(text, encoding="utf-8")
        return briefs.dev_notes(str(task), None)

    def test_a_task_that_removes_wording_asks_for_the_search_over_the_changed_files(self):
        for text in (
            "# task-1: briefs and comments drop the wave wording\n",
            "# task-1: x\nDone: C1 no task wave wording is left in the file\n",
            '# task-1: x\nGoal: remove every mention of "wave" from the messages\n',
            "# task-1: x\nDone: C1 the help texts no longer say wave\n",
            "# task-1: x\nGoal: `old_key` is renamed to `new_key` in every message\n",
        ):
            with self.subTest(text=text):
                note = self.note(text)
                self.assertIn("git grep -n -i -w '<word>' -- <each source file you changed or moved>", note)
                self.assertIn("word left:", note)

    def test_another_task_gets_no_such_line(self):
        for text in (
            "# task-1: add a limit\nDone: C1 the limit holds\n",
            "# task-1: x\nPattern: rename a to b\n",
            "# task-1: remove the dead helper\n",
            "# task-1: the gate no longer fails\n",
        ):
            with self.subTest(text=text):
                self.assertNotIn("git grep -n -i -w", self.note(text))


if __name__ == "__main__":
    unittest.main()
