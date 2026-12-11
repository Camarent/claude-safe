"""pipeline.graph: a repeat wave merge id (merge-w<N>-<k> or merge-w<N>-g<k>) that is DONE closes wave N; partial and late merges never do."""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import graph, graph_batch
from pipeline.configuration import DONE, EV_REPORT, FAIL
from tests.support.graph_units import ev

FLAGS = {"merge": True}


def merge_done(step_id, verdict=DONE):
    """A merge step report event for STEP_ID with VERDICT."""
    return ev(EV_REPORT, step_id, verdict=verdict, role="merger")


class RepeatMergeClosesWave(unittest.TestCase):
    def test_repeat_merge_k_closes_wave(self):
        evs = [merge_done("merge-w1-3")]
        self.assertTrue(graph_batch._merge_closed(evs, FLAGS, 1))

    def test_fix_gate_merge_g_closes_wave(self):
        evs = [merge_done("merge-w1-g1")]
        self.assertTrue(graph_batch._merge_closed(evs, FLAGS, 1))

    def test_partial_merge_does_not_close_wave(self):
        evs = [merge_done("merge-w1-p1")]
        self.assertFalse(graph_batch._merge_closed(evs, FLAGS, 1))

    def test_late_merge_does_not_close_wave(self):
        evs = [merge_done("merge-w1-late")]
        self.assertFalse(graph_batch._merge_closed(evs, FLAGS, 1))

    def test_failed_repeat_merge_does_not_close_wave(self):
        evs = [merge_done("merge-w1-3", verdict=FAIL)]
        self.assertFalse(graph_batch._merge_closed(evs, FLAGS, 1))

    def test_other_wave_does_not_close_wave(self):
        evs = [merge_done("merge-w10-3")]
        self.assertFalse(graph_batch._merge_closed(evs, FLAGS, 1))


class UnmergedDoneListsRepeatMerge(unittest.TestCase):
    def test_done_task_lists_when_only_fix_gate_merge_done(self):
        tasks = [{"id": "alpha", "wave": 1}]
        evs = [merge_done("merge-w1-g1")]
        with mock.patch.object(graph, "_unmerged_done", return_value=["alpha"]):
            lost = graph.unmerged_done_ids(SimpleNamespace(dir="."), evs, tasks)
        self.assertEqual(lost, ["alpha"])


if __name__ == "__main__":
    unittest.main()
