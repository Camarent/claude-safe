"""The dev and the reviewer brief of a task carry the backlog entry the task closes, and its card."""

import argparse
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import briefs, entry_cards

LINE = "- L7 2026-12-30 [bug] a cut run loses its rows | done: a cut run keeps every row | src: docs/a.md,docs/b.md | from: demo"
OTHER = "- L8 2026-12-30 [bug] the total is wrong | done: the total counts each row | from: demo"


class EntryBriefTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        env = mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1", "ORCH_NO_INDEX": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.write("pipeline.json", json.dumps({"worktrees": False, "testrun": False, "qualityrun": False}))
        self.write(".work/f/feedback/entries.md", f"{LINE}\n{OTHER}\n")
        self.write(".work/f/task-1.md", "# task-1: L7: keep the rows\n\nTest: x\nDone: rows stay\n")
        self.write(".work/f/task-2.md", "# task-2: clean up\n\nTest: x\nDone: tidy\n")

    def write(self, rel, text):
        path = Path(self.root, rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def briefs(self, task="task-1", stage="f"):
        a = argparse.Namespace(dir=self.root, stage=stage)
        return [briefs.prompt_for(a, {"id": task}, role, "", "a1") for role in ("dev", "reviewer")]

    def test_dev_and_reviewer_briefs_hold_the_full_entry_line(self):
        for brief in self.briefs():
            self.assertIn(LINE, brief)
            self.assertNotIn(OTHER, brief)

    def test_the_card_of_the_entry_goes_along(self):
        self.write(".work/f/cards/L7.md", "## Scenarios\n- cut after row 2: rows 1 and 2 stay\n")
        for brief in self.briefs():
            self.assertIn("cut after row 2: rows 1 and 2 stay", brief)

    def test_a_phase_task_reads_the_entries_of_its_feature(self):
        self.write(".work/f/phases/01-a/task-1.md", "# task-1: L8: count\n\nTest: x\nDone: y\n")
        for brief in self.briefs(stage="f/phases/01-a"):
            self.assertIn(OTHER, brief)

    def test_a_task_that_names_no_entry_gets_none_when_there_are_two(self):
        for brief in self.briefs("task-2"):
            self.assertNotIn("Backlog entry of this task", brief)

    def test_the_only_entry_of_a_feature_belongs_to_every_task(self):
        self.write(".work/f/feedback/entries.md", f"{LINE}\n")
        for brief in self.briefs("task-2"):
            self.assertIn(LINE, brief)

    def test_an_entry_header_wins_over_the_title(self):
        self.write(".work/f/task-1.md", "# task-1: L7: keep the rows\nEntry: L8\n\nTest: x\nDone: rows stay\n")
        self.assertEqual([e.id for e in entry_cards.task_entries(self.root, "f", "task-1")], ["L8"])

    def test_the_setting_turns_it_off(self):
        self.write("pipeline.json", json.dumps({"worktrees": False, "testrun": False, "qualityrun": False, "entry_briefs": False}))
        for brief in self.briefs():
            self.assertNotIn(LINE, brief)


if __name__ == "__main__":
    unittest.main()
