"""pipeline.graph: a repeat merge id (merge-b<N>-<k> or merge-b<N>-g<k>) that is DONE closes batch N."""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import graph, graph_merge_steps
from pipeline.configuration import DONE, EV_DISPATCH, EV_REPORT, FAIL
from tests.support.graph_units import ev


def merge_done(step_id, verdict=DONE):
    """A merge step report event for STEP_ID with VERDICT."""
    return ev(EV_REPORT, step_id, verdict=verdict, role="merger")


class RepeatMergeClosesBatch(unittest.TestCase):
    def test_repeat_merge_k_closes_batch(self):
        evs = [merge_done("merge-b1-3")]
        self.assertTrue(graph_merge_steps.ladder_done(evs, "b1"))

    def test_fix_gate_merge_g_closes_batch(self):
        evs = [merge_done("merge-b1-g1")]
        self.assertTrue(graph_merge_steps.ladder_done(evs, "b1"))

    def test_failed_repeat_merge_does_not_close_batch(self):
        evs = [merge_done("merge-b1-3", verdict=FAIL)]
        self.assertFalse(graph_merge_steps.ladder_done(evs, "b1"))

    def test_other_batch_does_not_close_batch(self):
        evs = [merge_done("merge-b10-3")]
        self.assertFalse(graph_merge_steps.ladder_done(evs, "b1"))


class UnmergedDoneListsRepeatMerge(unittest.TestCase):
    def test_done_task_lists_when_only_fix_gate_merge_done(self):
        tasks = [{"id": "alpha"}]
        evs = [ev(EV_DISPATCH, "merge-b1", tasks=["alpha"]), merge_done("merge-b1-g1")]
        with mock.patch.object(graph, "_unmerged_done", return_value=["alpha"]):
            lost = graph.unmerged_done_ids(SimpleNamespace(dir="."), evs, tasks)
        self.assertEqual(lost, ["alpha"])


if __name__ == "__main__":
    unittest.main()
