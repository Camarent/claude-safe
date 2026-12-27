"""pipeline.graph_legacy: the old-form reader of TASKS.md and of merge dispatches (new form: `Graph: depends` header)."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import EV_DISPATCH, EV_SKIP
from pipeline.graph_legacy import effective_depends, is_new_form, merge_batches, read_tasks


class TasksFileCase(unittest.TestCase):
    def write_tasks(self, text):
        """Writes TASKS.md with `text` into a temp dir removed at cleanup; -> its path."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "TASKS.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path


def by_id(tasks):
    """-> {task id: task dict} for asserts."""
    return {t["id"]: t for t in tasks}


class NewFormTests(TasksFileCase):
    def test_header_line_marks_new_form(self):
        self.assertTrue(is_new_form("# T\nGraph: depends\n- task-1 first\n"))

    def test_plan_without_header_is_old_form(self):
        self.assertFalse(is_new_form("# T\n## Graph\nwave 1: task-1\n- task-1 first\n"))

    def test_new_form_reads_no_wave(self):
        path = self.write_tasks("Graph: depends\n- task-1 first\n- task-2 second\nwave 1: task-1 | wave 2: task-2\n")
        tasks = read_tasks(path)
        self.assertEqual([t["id"] for t in tasks], ["task-1", "task-2"])
        for t in tasks:
            self.assertNotIn("wave", t)

    def test_new_form_uses_depends_lines(self):
        path = self.write_tasks("Graph: depends\n- task-1 first\n- task-2 second\n  Depends: task-1\n")
        self.assertEqual(by_id(read_tasks(path))["task-2"]["depends"], ["task-1"])


class OldFormDependsTests(TasksFileCase):
    def test_explicit_depends_lines_are_used(self):
        path = self.write_tasks("## Graph\nwave 1: task-1, task-2 | wave 2: task-3\n- task-1 a\n- task-2 b\n- task-3 c\n  Depends: task-1\n")
        self.assertEqual(effective_depends(read_tasks(path))["task-3"], ("task-1",))

    def test_plan_without_depends_waits_for_previous_wave(self):
        path = self.write_tasks("## Graph\nwave 1: task-1, task-2 | wave 2: task-3\n- task-1 a\n- task-2 b\n- task-3 c\n")
        deps = effective_depends(read_tasks(path))
        self.assertEqual(deps["task-3"], ("task-1", "task-2"))
        self.assertEqual(deps["task-1"], ())

    def test_read_tasks_adds_no_derived_depends_to_old_plan(self):
        path = self.write_tasks("## Graph\nwave 1: task-1 | wave 2: task-2\n- task-1 a\n- task-2 b\n")
        self.assertNotIn("depends", by_id(read_tasks(path))["task-2"])

    def test_task_outside_graph_keeps_its_later_wave(self):
        path = self.write_tasks("## Graph\nwave 1: task-1 | wave 2: task-2\n- task-1 a\n- task-2 b\n- task-3 c\n")
        self.assertEqual(by_id(read_tasks(path))["task-3"]["wave"], 3)
        self.assertEqual(effective_depends(read_tasks(path))["task-3"], ("task-2",))

    def test_manual_step_blocks_every_later_wave(self):
        path = self.write_tasks("## Graph\nwave 1: task-1, ops-1 | wave 2: task-2\n- task-1 a\n- ops-1 manual: sign off\n- task-2 b\n  Depends: task-1\n")
        self.assertEqual(effective_depends(read_tasks(path))["task-2"], ("task-1", "ops-1"))


class MergeBatchTests(unittest.TestCase):
    TASKS = [
        {"id": "task-1", "wave": 1},
        {"id": "task-2", "wave": 1},
        {"id": "task-3", "wave": 2},
    ]

    def test_base_merge_gives_wave_key(self):
        evs = [{"ev": EV_DISPATCH, "task": "merge-w1", "tasks": ["task-1"]}]
        self.assertEqual([b.key for b in merge_batches(evs, self.TASKS)], ["w1"])

    def test_late_and_partial_merges_give_numbered_keys(self):
        evs = [
            {"ev": EV_DISPATCH, "task": "merge-w1-late", "tasks": ["task-1"]},
            {"ev": EV_DISPATCH, "task": "merge-w1-late2", "tasks": ["task-2"]},
            {"ev": EV_DISPATCH, "task": "merge-w1-p3", "tasks": ["task-2"]},
        ]
        self.assertEqual([b.key for b in merge_batches(evs, self.TASKS)], ["w1-late1", "w1-late2", "w1-p3"])

    def test_members_come_from_dispatch_tasks_field(self):
        evs = [{"ev": EV_DISPATCH, "task": "merge-w1", "tasks": ["task-2"]}]
        self.assertEqual(merge_batches(evs, self.TASKS)[0].members, ("task-2",))

    def test_members_fall_back_to_wave_of_plan(self):
        evs = [{"ev": EV_DISPATCH, "task": "merge-w1"}]
        self.assertEqual(merge_batches(evs, self.TASKS)[0].members, ("task-1", "task-2"))

    def test_ladder_step_ids_are_no_batch(self):
        evs = [{"ev": EV_DISPATCH, "task": "merge-w1-2"}, {"ev": EV_DISPATCH, "task": "task-1"}]
        self.assertEqual(merge_batches(evs, self.TASKS), [])

    def test_skip_of_wave_merge_closes_its_batches_only(self):
        evs = [
            {"ev": EV_DISPATCH, "task": "merge-w1", "tasks": ["task-1"]},
            {"ev": EV_DISPATCH, "task": "merge-w1-late", "tasks": ["task-2"]},
            {"ev": EV_DISPATCH, "task": "merge-w2", "tasks": ["task-3"]},
            {"ev": EV_SKIP, "task": "merge-w1"},
        ]
        closed = {b.key: b.closed for b in merge_batches(evs, self.TASKS)}
        self.assertEqual(closed, {"w1": True, "w1-late1": True, "w2": False})


class NewFormTaskFileDependsTests(TasksFileCase):
    def test_task_file_depends_line_is_read_by_read_tasks(self):
        path = self.write_tasks("# T\nGraph: depends\n\n## Tasks\n- task-1 first\n- task-2 second\n")
        with open(os.path.join(os.path.dirname(path), "task-2.md"), "w", encoding="utf-8") as fh:
            fh.write("# task-2\nDepends: task-1\n")
        self.assertEqual(by_id(read_tasks(path))["task-2"]["depends"], ["task-1"])

    def test_task_without_task_file_has_empty_depends(self):
        path = self.write_tasks("# T\nGraph: depends\n\n## Tasks\n- task-1 first\n")
        self.assertEqual(by_id(read_tasks(path))["task-1"]["depends"], [])


if __name__ == "__main__":
    unittest.main()
