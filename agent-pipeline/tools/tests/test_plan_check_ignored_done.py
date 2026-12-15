"""plan_outputs.check_output_paths `ignored-done:` rule: a Done, Goal or Test clause that names a git-ignored path is a problem, in any written form (bare folder word, trailing slash, glob, stage placeholder); a tracked path is not. The verdicts hold in a bare repo fixture with no claude-safe files."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_outputs

TID = "task-1"  # task id; asserts use this name, not the literal (path-dependent check)
PREFIX = f"ignored-done: {TID}: path `"  # the start of every ignored-done problem for TID


class IgnoredDoneTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="bare-repo-")
        self.addCleanup(shutil.rmtree, self.root, True)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        with open(os.path.join(self.root, ".gitignore"), "w", encoding="utf-8") as f:
            f.write("build/\nscratch\n")
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)

    def verdicts(self, body):
        with open(os.path.join(self.d, f"{TID}.md"), "w", encoding="utf-8") as f:
            f.write(f"Predicted paths: src/a.py\n{body}")
        return plan_outputs.check_output_paths(self.d, TID, self.root)

    def test_bare_folder_word_on_done_line_fails(self):
        probs = self.verdicts("Done: the note goes into scratch.\n")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(PREFIX + "scratch`"))

    def test_trailing_slash_folder_fails(self):
        probs = self.verdicts("Done: the note goes into `build/`.\n")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(PREFIX + "build/`"))

    def test_glob_under_ignored_folder_fails(self):
        probs = self.verdicts("Done: notes go to build/*.log\n")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(PREFIX + "build/*.log`"))

    def test_stage_placeholder_under_ignored_folder_fails(self):
        probs = self.verdicts("Done: note at build/<stage>/out.md\n")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(PREFIX + "build/<stage>/out.md`"))

    def test_tracked_path_gives_no_problem(self):
        self.assertEqual(self.verdicts("Done: note at src/a.py, see the plan\n"), [])

    def test_problem_tells_planner_the_fix(self):
        probs = self.verdicts("Done: the note goes into scratch.\n")
        self.assertIn("name a tracked file or an ops-N step for the lead", probs[0])


if __name__ == "__main__":
    unittest.main()
