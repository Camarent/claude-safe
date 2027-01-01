"""The dev and the reviewer brief of a task carry the backlog entry the task closes."""

import argparse
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import briefs, feature_entries
from pipeline.configuration.entry_flow import ENTRY_PARTS_MAX

LINE = "- L7 2026-12-30 [bug] a cut run loses its rows | done: a cut run keeps every row | src: docs/a.md,docs/b.md | from: demo"
OTHER = "- L8 2026-12-30 [bug] the total is wrong | done: the total counts each row | from: demo"


class EntryCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        env = mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1", "ORCH_NO_INDEX": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.write("pipeline.local.json", json.dumps({"worktrees": False, "testrun": False, "qualityrun": False}))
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


class EntryBriefTest(EntryCase):
    def test_dev_and_reviewer_briefs_hold_the_full_entry_line(self):
        for brief in self.briefs():
            self.assertIn(LINE, brief)
            self.assertNotIn(OTHER, brief)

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
        self.assertEqual([e.id for e in feature_entries.task_entries(self.root, "f", "task-1")], ["L8"])


class SplitEntryTest(EntryCase):
    """An entry that several tasks carry: the brief of each names the parts of the others, and no reviewer fails a task for them."""

    PLANNED, MERGED = "(planned, its own dev builds it)", "(merged, in the stage base)"
    NO_FAIL = "What a task listed below carries is no finding: do not FAIL for it"

    def setUp(self):
        super().setUp()
        titles = {"task-1": "L7 write the rows", "task-2": "L7 list the rows", "task-3": "L8 count"}
        for tid, title in titles.items():
            self.write(f".work/f/{tid}.md", f"# {tid}: {title}\n\nTest: x\nDone: y\n")
        self.plan(titles)

    def plan(self, titles, stage="f"):
        self.write(f".work/{stage}/TASKS.md", "# Stage\n\n## Tasks\n" + "".join(f"- {tid} {title} - review: task\n" for tid, title in titles.items()))

    def test_a_planned_task_is_not_failed_for_the_part_of_the_next_one(self):
        dev, reviewer = self.briefs()
        for brief in (dev, reviewer):
            self.assertIn(LINE, brief)
            self.assertIn(f"- task-2 {self.PLANNED}: L7 list the rows\n", brief)
            self.assertNotIn("- task-3 (", brief, "another entry")
            self.assertNotIn("- task-1 (", brief, "the task itself")
        self.assertIn(self.NO_FAIL, reviewer)
        self.assertNotIn("the entry's own case broken is a FAIL", reviewer)
        self.assertIn("leave the parts of the tasks listed below to them", dev)

    def test_a_fix_task_is_not_failed_for_the_parts_merged_into_its_base(self):
        self.write(".work/f/task-4.md", "# task-4: audit-arch/A1: keep the name\nEntry: L7\n\nTest: x\nDone: y\n")
        self.plan({"task-1": "L7 write the rows", "task-2": "L7 list the rows", "task-4": "audit-arch/A1 keep the name"})
        self.write(".work/f/merged-tasks.json", '["task-1", "task-2"]')
        reviewer = self.briefs("task-4")[1]
        self.assertIn(f"- task-1 {self.MERGED}: L7 write the rows\n- task-2 {self.MERGED}: L7 list the rows\n", reviewer)
        self.assertIn(self.NO_FAIL, reviewer)
        self.assertIn("the stage base holds the merged work already", reviewer)
        self.assertIn(f"- task-4 {self.PLANNED}", self.briefs("task-1")[1], "its header names the entry, not its title")

    def test_the_tasks_of_the_other_phases_count_also_without_their_files(self):
        self.plan({"task-1": "L7 read the rows"}, "f/phases/02-b")
        self.write(".work/f/phases/02-b/task-1.md", "# task-1: L7 read the rows\n\nTest: x\nDone: y\n")
        self.plan({"task-1": "L7 save the rows"}, "f/phases/01-a")
        self.write(".work/f/phases/01-a/merged-tasks.json", '["task-1"]')
        reviewer = self.briefs(stage="f/phases/02-b")[1]
        self.assertIn(f"- 01-a/task-1 {self.MERGED}: L7 save the rows\n", reviewer)

    def test_an_entry_of_one_task_is_judged_whole(self):
        reviewer = self.briefs("task-3")[1]
        self.assertIn("the entry's own case broken is a FAIL", reviewer)
        self.assertNotIn(self.NO_FAIL, reviewer)

    def test_a_long_list_is_cut_with_the_count_of_the_rest(self):
        self.plan({f"task-{n}": "L7 a part" for n in range(1, ENTRY_PARTS_MAX + 5)})
        reviewer = self.briefs()[1]
        self.assertEqual(reviewer.count(self.PLANNED), ENTRY_PARTS_MAX)
        self.assertIn("- and 2 more of the feature\n", reviewer)

    def test_an_unreadable_merge_record_stops_no_brief(self):
        self.write(".work/f/merged-tasks.json", "{")
        self.assertIn(f"- task-2 {self.PLANNED}", self.briefs()[1])


if __name__ == "__main__":
    unittest.main()
