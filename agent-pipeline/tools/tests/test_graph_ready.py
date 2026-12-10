"""Readiness selection: a task starts when its dependencies are merged and its paths are free; a wave merges when every member passed."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.graph_ready import GraphTask, mergeable, startable

A = GraphTask("A", 1, ())
B = GraphTask("B", 2, ("A",))
C = GraphTask("C", 3, ("A",))
TASKS = [A, B, C]
SHARED = [("pkg/shared.py", "")]
FREE = [("pkg/other.py", "")]


class StartableTest(unittest.TestCase):
    def test_dependent_starts_when_its_dependency_is_merged(self):
        got = startable(TASKS, started={"A", "B"}, merged={"A"}, modes={}, limit=0)
        self.assertEqual(got, ["C"])

    def test_task_sharing_a_path_with_a_started_task_waits(self):
        modes = {"B": SHARED, "C": SHARED}
        got = startable(TASKS, started={"A", "B"}, merged={"A"}, modes=modes, limit=0)
        self.assertEqual(got, [])

    def test_task_on_a_free_path_starts_beside_a_started_task(self):
        modes = {"B": SHARED, "C": FREE}
        got = startable(TASKS, started={"A", "B"}, merged={"A"}, modes=modes, limit=0)
        self.assertEqual(got, ["C"])

    def test_limit_caps_the_returned_ids(self):
        got = startable(TASKS, started=set(), merged=set(), modes={}, limit=1)
        self.assertEqual(got, ["A"])

    def test_zero_limit_means_no_cap(self):
        got = startable([A, GraphTask("D", 1, ())], started=set(), merged=set(), modes={}, limit=0)
        self.assertEqual(got, ["A", "D"])

    def test_unmerged_dependency_blocks_the_task(self):
        got = startable(TASKS, started={"A"}, merged=set(), modes={}, limit=0)
        self.assertEqual(got, [])

    def test_two_chosen_tasks_on_one_path_do_not_start_together(self):
        tasks = [GraphTask("X", 1, ()), GraphTask("Y", 1, ())]
        modes = {"X": SHARED, "Y": SHARED}
        got = startable(tasks, started=set(), merged=set(), modes=modes, limit=0)
        self.assertEqual(got, ["X"])


class MergeableTest(unittest.TestCase):
    def test_not_mergeable_while_a_member_has_not_passed(self):
        members = [B, C]
        self.assertFalse(mergeable(members, passed={"B"}, merged={"A"}))

    def test_mergeable_when_all_passed_and_dependencies_merged(self):
        members = [B, C]
        self.assertTrue(mergeable(members, passed={"B", "C"}, merged={"A"}))

    def test_member_dependency_inside_the_wave_counts_as_satisfied(self):
        members = [A, B]
        self.assertTrue(mergeable(members, passed={"A", "B"}, merged=set()))


if __name__ == "__main__":
    unittest.main()
