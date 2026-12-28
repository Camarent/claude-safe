"""plan_filing_paths.filing_path_problems: a Done line that says the task edits no tracked file, with a Predicted path outside WORK_DIR, is a `filing-paths:` error; paths under WORK_DIR, no path, or a Done without the phrase pass. check_stage runs it."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_stage, plan_filing_paths
from pipeline.configuration import FILING_PREFIX, WORK_DIR
from pipeline.plan_problem import ERROR, Problem
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"
TRACKED = "agent-pipeline/tools/pipeline/plan_check.py"
SCRATCH = f"{WORK_DIR}/feature/notes.md"


class FilingPathsTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()

    def task(self, paths, done):
        Path(self.d, TID + ".md").write_text(f"# T\nPredicted paths: {paths}\nDone: {done}\n", encoding="utf-8")
        return plan_filing_paths.filing_path_problems(self.d, TID)

    def test_phrase_with_tracked_path_is_error(self):
        probs = self.task(TRACKED, "the task edits no tracked file.")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(FILING_PREFIX))
        self.assertEqual(Problem.parse(probs[0]).level, ERROR)

    def test_filing_only_phrase_with_tracked_path_is_error(self):
        self.assertEqual(len(self.task(TRACKED, "filing-only, the note is written.")), 1)

    def test_phrase_with_only_work_dir_paths_is_clean(self):
        self.assertEqual(self.task(SCRATCH, "the task edits no tracked file."), [])

    def test_phrase_with_no_paths_is_clean(self):
        self.assertEqual(self.task("", "the task edits no tracked file."), [])

    def test_no_code_change_alone_is_clean(self):
        self.assertEqual(self.task(TRACKED, "no code change, the doc is updated."), [])

    def test_phrase_in_goal_only_is_clean(self):
        Path(self.d, TID + ".md").write_text(
            f"# T\nGoal: the task edits no tracked file.\nPredicted paths: {TRACKED}\nDone: the check passes.\n",
            encoding="utf-8",
        )
        self.assertEqual(plan_filing_paths.filing_path_problems(self.d, TID), [])

    def test_check_stage_reports_the_filing_error(self):
        Path(self.d, "TASKS.md").write_text(
            f"## Tasks\n- [ ] {TID} one - owner: haiku - review: wave W1, haiku\n\n## Graph\nwave 1: {TID}\n",
            encoding="utf-8",
        )
        Path(self.d, TID + ".md").write_text(
            f"Predicted paths: {TRACKED}\nDone: the task edits no tracked file.\n",
            encoding="utf-8",
        )
        _, probs = plan_check_stage.check_stage(self.d, repo=self.d)
        self.assertTrue(any(p.startswith(FILING_PREFIX) for p in probs), probs)


if __name__ == "__main__":
    unittest.main()
