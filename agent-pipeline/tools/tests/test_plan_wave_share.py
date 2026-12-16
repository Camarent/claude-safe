"""plan_wave_share.wave_share_problems: a task that names a tracked file in Goal or Done, while a same-wave task lists it in Predicted paths, is a `wave-share:` error; other waves and untracked or prose-only names are not."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import gitx, plan_wave_share
from tests.support.tmpdirs import tracked_mkdtemp

SRC = "src/widget.py"
OTHER = "src/draft.py"


class WaveShareTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        gitx.run(self.d, "init", "-q")
        Path(self.d, "src").mkdir()
        Path(self.d, SRC).write_text("x = 1\n", encoding="utf-8")
        gitx.run(self.d, "add", "-A")

    def write(self, tid, predicted, done):
        Path(self.d, tid + ".md").write_text(f"Predicted paths: `{predicted}`\nDone: {done}\n", encoding="utf-8")

    def ents(self, wave_a, wave_b):
        return [{"id": "task-1", "wave": wave_a}, {"id": "task-2", "wave": wave_b}]

    def test_same_wave_done_names_file_another_task_lists_is_an_error(self):
        self.write("task-1", SRC, "C1 the constant is set")
        self.write("task-2", "docs/other.md", f"C1 {SRC} gains a docstring")
        probs = plan_wave_share.wave_share_problems(self.d, self.ents("1", "1"))
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("wave-share:"))
        self.assertIn(SRC, probs[0])

    def test_different_waves_are_not_an_error(self):
        self.write("task-1", SRC, "C1 the constant is set")
        self.write("task-2", "docs/other.md", f"C1 {SRC} gains a docstring")
        self.assertEqual(plan_wave_share.wave_share_problems(self.d, self.ents("1", "2")), [])

    def test_basename_in_prose_that_is_no_tracked_path_is_not_an_error(self):
        self.write("task-1", SRC, "C1 the constant is set")
        self.write("task-2", "docs/other.md", "C1 widget.py gains a docstring")
        self.assertEqual(plan_wave_share.wave_share_problems(self.d, self.ents("1", "1")), [])

    def test_untracked_file_named_in_done_is_not_an_error(self):
        Path(self.d, OTHER).write_text("y = 2\n", encoding="utf-8")
        self.write("task-1", OTHER, "C1 the constant is set")
        self.write("task-2", "docs/other.md", f"C1 {OTHER} gains a docstring")
        self.assertEqual(plan_wave_share.wave_share_problems(self.d, self.ents("1", "1")), [])

    def test_file_the_named_task_also_lists_is_not_an_error(self):
        self.write("task-1", SRC, "C1 the constant is set")
        self.write("task-2", SRC, f"C1 {SRC} gains a docstring")
        self.assertEqual(plan_wave_share.wave_share_problems(self.d, self.ents("1", "1")), [])


if __name__ == "__main__":
    unittest.main()
