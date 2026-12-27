"""Merge keys of the ladder: a key w<N> gives the old wave ids, a batch key b<k> gives its own ids; next_batch_key counts batch ids only."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import graph_merge_fix, graph_merge_steps
from pipeline.configuration import DONE, EV_REPORT, FAIL


def _report(task, verdict):
    return {"ev": EV_REPORT, "task": task, "id": f"r-{task}", "role": "merger", "verdict": verdict, "file": "rep.md"}


class LadderIds(unittest.TestCase):
    """The step ids a merge key produces: run_phase is recorded, not run."""

    def setUp(self):
        self.ids = []
        self.events: list[dict] = []
        self.a = mock.Mock(dir="/nonexistent", stage="s")
        for mod in (graph_merge_steps, graph_merge_fix):
            self.patch(mod, "run_phase", side_effect=self._record)
        self.patch(graph_merge_steps, "_has_job_branches", return_value=True)
        self.patch(graph_merge_steps, "_wave_parts", return_value=[])
        self.patch(graph_merge_steps, "merge_prompt", return_value="p")
        self.patch(graph_merge_steps, "project", return_value={})
        self.patch(graph_merge_steps, "append_event", side_effect=lambda _log, ev: self.events.append(ev))
        self.patch(graph_merge_steps, "run_index", return_value=0)
        self.patch(graph_merge_steps, "reexec_after_merge")
        self.patch(graph_merge_fix, "already_merged", return_value=False)
        self.patch(graph_merge_fix, "flag_resolved")
        self.patch(graph_merge_fix, "superset_step", return_value=(False, None))
        self.patch(graph_merge_fix, "merge_fix_prompt", return_value="p")
        self.patch(graph_merge_fix, "_fix_gate_prompt", return_value="p")
        self.patch(graph_merge_fix, "model_for", return_value=(None, ""))

    def patch(self, mod, name, **kw):
        p = mock.patch.object(mod, name, **kw)
        p.start()
        self.addCleanup(p.stop)

    def _record(self, a, evs, steps, n):
        self.ids += [s["id"] for s in steps]
        return None

    def test_batch_key_ids(self):  # C1: b3 gives merge-b3, merge-fix-b3, merge-b3-2, fix-gate-b3, merge-b3-g1, index-b3, pr-push-b3
        graph_merge_steps.merge_wave(self.a, [_report("merge-b3", FAIL)], [], "b3", 0)
        graph_merge_steps.refresh_index(self.a, "b3")
        self.assertEqual(
            self.ids,
            ["merge-b3", "merge-fix-b3", "merge-b3-2"],
        )
        self.assertEqual([e["task"] for e in self.events], ["index-b3"])
        self.assertEqual(graph_merge_steps.pr_push_id("b3"), "pr-push-b3")
        self.ids.clear()
        graph_merge_fix.fix_gate(self.a, [_report("fix-gate-b3", DONE)], [], "b3", 0, [], "cmd", "rep.md")
        self.assertEqual(self.ids, ["fix-gate-b3", "merge-b3-g1"])

    def test_wave_key_gives_old_ids(self):  # C3: key w3 gives the old ids
        graph_merge_steps.merge_wave(self.a, [_report("merge-w3", FAIL)], [], "w3", 0)
        graph_merge_steps.refresh_index(self.a, "w3")
        self.assertEqual(self.ids, ["merge-w3", "merge-fix-w3", "merge-w3-2"])
        self.assertEqual([e["task"] for e in self.events], ["index-w3"])
        self.assertEqual(graph_merge_steps.wave_key(3), "w3")
        self.assertEqual(graph_merge_steps.pr_push_id("w3"), "pr-push-w3")

    def test_fix_gate_wave_key_gives_old_ids(self):
        graph_merge_fix.fix_gate(self.a, [_report("fix-gate-w3", DONE)], [], "w3", 0, [], "cmd", "rep.md")
        self.assertEqual(self.ids, ["fix-gate-w3", "merge-w3-g1"])


class NextBatchKey(unittest.TestCase):
    def test_first_batch_is_b1(self):  # C2
        self.assertEqual(graph_merge_steps.next_batch_key([]), "b1")

    def test_old_wave_ids_do_not_count(self):  # C2
        evs = [{"ev": "x", "task": "merge-w9"}, {"ev": "x", "task": "merge-w9-late"}]
        self.assertEqual(graph_merge_steps.next_batch_key(evs), "b1")

    def test_next_after_highest_batch(self):  # C2: k = 1 + the highest batch number
        evs = [{"ev": "x", "task": "merge-b1"}, {"ev": "x", "task": "merge-b3-2"}, {"ev": "x", "task": "merge-b2-g1"}, {"ev": "x"}]
        self.assertEqual(graph_merge_steps.next_batch_key(evs), "b4")


class BatchKeyPrefix(unittest.TestCase):
    def test_b1_does_not_match_b11(self):  # C4
        evs = [_report("merge-b11", DONE)]
        self.assertFalse(graph_merge_steps.ladder_done(evs, "b1"))
        self.assertTrue(graph_merge_steps.ladder_done(evs, "b11"))
        self.assertTrue(graph_merge_steps.ladder_done([_report("merge-b1", DONE)], "b1"))
