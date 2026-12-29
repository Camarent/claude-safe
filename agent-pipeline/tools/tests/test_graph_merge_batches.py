"""Merge keys of the ladder: a key w<N> gives the old wave ids, a batch key b<k> gives its own ids; next_batch_key counts batch ids only."""

import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import graph, graph_batch, graph_legacy, graph_merge_fix, graph_merge_steps
from pipeline.configuration import DONE, EV_DISPATCH, EV_REPORT, FAIL
from pipeline.graph_ready import GraphTask, startable
from tests.support.graph_units import NOFLAGS, Base, done, passed

NEW_HEADER = "Graph: depends\n"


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
        self.patch(graph_merge_steps, "request_reexec")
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
        graph_merge_fix.fix_gate(graph_merge_fix.MergeWave(self.a, [_report("fix-gate-b3", DONE)], [], "b3", 0, [], "cmd"), "rep.md")
        self.assertEqual(self.ids, ["fix-gate-b3", "merge-b3-g1"])

    def test_wave_key_gives_old_ids(self):  # C3: key w3 gives the old ids
        graph_merge_steps.merge_wave(self.a, [_report("merge-w3", FAIL)], [], "w3", 0)
        graph_merge_steps.refresh_index(self.a, "w3")
        self.assertEqual(self.ids, ["merge-w3", "merge-fix-w3", "merge-w3-2"])
        self.assertEqual([e["task"] for e in self.events], ["index-w3"])
        self.assertEqual(graph_merge_steps.wave_key(3), "w3")
        self.assertEqual(graph_merge_steps.pr_push_id("w3"), "pr-push-w3")

    def test_fix_gate_wave_key_gives_old_ids(self):
        graph_merge_fix.fix_gate(graph_merge_fix.MergeWave(self.a, [_report("fix-gate-w3", DONE)], [], "w3", 0, [], "cmd"), "rep.md")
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


class BatchLadders(unittest.TestCase):
    def test_base_dispatch_carries_its_members(self):  # C1: the members are fixed on the base dispatch
        evs = [{"ev": EV_DISPATCH, "task": "merge-b2", "tasks": ["task-1", "task-3"]}, {"ev": EV_DISPATCH, "task": "merge-b2-2"}]
        (b,) = graph_legacy.batch_ladders(evs)
        self.assertEqual((b.key, b.members), ("b2", ("task-1", "task-3")))

    def test_one_base_per_batch_key(self):  # C2: ladder ids of a batch are not batches of their own
        evs = [{"ev": EV_DISPATCH, "task": "merge-b11", "tasks": ["task-1"]}, {"ev": EV_DISPATCH, "task": "merge-b11-g1"}]
        self.assertEqual([b.key for b in graph_legacy.batch_ladders(evs)], ["b11"])


class StartOrder(unittest.TestCase):
    def test_startable_follows_task_list_not_wave_label(self):  # C5
        tasks = [GraphTask("B", 2, ()), GraphTask("A", 1, ())]
        self.assertEqual(startable(tasks, started=set(), merged=set(), modes={}, limit=0), ["B", "A"])


class ClosedBatchMerged(unittest.TestCase):
    """The merged state of one decide: a task is merged when a closed batch covers its last dev DONE report."""

    def setUp(self):
        self.patch(graph_batch, "next_step", return_value=None)
        self.a = mock.Mock(dir="/nonexistent", stage="s")
        self.tasks = [{"id": "task-1"}, {"id": "task-2"}]
        self.dev_done = {"ev": EV_REPORT, "task": "task-1", "id": "d-task-1", "role": "dev", "verdict": DONE}
        self.batch = {"ev": EV_DISPATCH, "task": "merge-b1", "tasks": ["task-1"]}

    def patch(self, mod, name, **kw):
        p = mock.patch.object(mod, name, **kw)
        p.start()
        self.addCleanup(p.stop)

    def merged(self, evs):
        return graph_batch.state(self.a, evs, self.tasks, {"merge": True}, set()).merged

    def test_closed_batch_marks_its_task_merged(self):  # C3, C4, C7: the closed batch covers the report
        evs = [self.dev_done, self.batch, _report("merge-b1", DONE)]
        self.assertEqual(self.merged(evs), {"task-1"})

    def test_open_batch_does_not_mark_merged(self):  # C2: a batch without its merge DONE holds the task
        evs = [self.dev_done, self.batch]
        self.assertEqual(self.merged(evs), set())

    def test_retried_task_leaves_closed_batch(self):  # C3: a newer dev DONE is not covered by the old batch
        retry = {"ev": EV_REPORT, "task": "task-1", "id": "d-task-1-2", "role": "dev", "verdict": DONE}
        evs = [self.dev_done, self.batch, _report("merge-b1", DONE), retry]
        self.assertEqual(self.merged(evs), set())


class DecideBatches(Base):
    """graph.decide on a new-form plan (`Graph: depends`): batches, manual steps, merge ids, bad Depends lines."""

    def setUp(self):
        super().setUp()
        self.patch(graph_merge_steps, "run_index", return_value=0)
        self.patch(graph_merge_steps, "request_reexec")

    def new_tasks(self, body, flags=NOFLAGS):
        """Writes the new-form TASKS.md: the header, the task lines of BODY, the flags."""
        (self.w / "TASKS.md").write_text(NEW_HEADER + body + f"\nflags: {flags}\nPRE-APPROVED: master merge\n", encoding="utf-8")

    def logged(self):
        """The events the log holds now: the decide steps append to it too (index refresh)."""
        return [json.loads(x) for x in (self.w / "orch.jsonl").read_text(encoding="utf-8").splitlines()]

    def dispatched(self, r):
        return [d["task"] for d in r.get("dispatches", [])]

    def test_manual_step_holds_only_its_dependents(self):  # C6
        self.new_tasks("- task-1 first\n- task-2 second\n  Depends: ops-1\n- task-3 third\n- ops-1 manual: sign the release\n")
        self.assertEqual(self.dispatched(graph.decide(self.a)), ["task-1", "task-3"])

    def test_no_worktrees_project_gets_the_batch_ids(self):  # C8: the merger agent gets the batch key too
        self.cfg(worktrees=False)
        self.new_tasks("- task-1 first\n- task-2 second\n")
        self.log(*passed("task-1", "a1"), *passed("task-2", "a3"))
        (d,) = graph.decide(self.a)["dispatches"]
        self.assertEqual((d["task"], d["agent"]), ("merge-b1", "merger"))

    def test_unknown_dependency_asks_the_lead(self):  # C9
        self.new_tasks("- task-1 first\n  Depends: task-9\n- task-2 second\n")
        r = graph.decide(self.a)
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("task-9", r["message"])

    def test_self_dependency_asks_the_lead(self):  # C9
        self.new_tasks("- task-1 first\n  Depends: task-1\n- task-2 second\n")
        r = graph.decide(self.a)
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("task-1 depends on itself", r["message"])

    def test_cycle_asks_the_lead(self):  # C9
        self.new_tasks("- task-1 first\n  Depends: task-2\n- task-2 second\n  Depends: task-1\n")
        r = graph.decide(self.a)
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("Depends cycle", r["message"])

    def test_index_runs_once_per_batch(self):  # C10
        self.cfg(worktrees=False)
        self.new_tasks("- task-1 first\n- task-2 second\n")
        self.log(*passed("task-1", "a1"), *passed("task-2", "a3"))
        self.assertEqual(self.dispatched(graph.decide(self.a)), ["merge-b1"])
        self.log(*done("merge-b1", "m1", "merger", DONE))
        graph.decide(self.a)
        self.assertEqual([e["task"] for e in self.logged() if e.get("task", "").startswith("index-")], ["index-b1"])
        graph.decide(self.a)
        self.assertEqual([e["task"] for e in self.logged() if e.get("task", "").startswith("index-")], ["index-b1"])

    def test_pr_push_runs_once_per_batch(self):  # C10: the push runs per batch, not once per stage
        self.cfg(worktrees=False)
        self.patch(graph.pr_mode, "pr_active", return_value=True)
        self.new_tasks("- task-1 first\n- task-2 second\n- task-3 third\n")
        self.log(*passed("task-1", "a1"), *passed("task-2", "a3"))
        self.assertEqual(self.dispatched(graph.decide(self.a)), ["merge-b1"])
        self.log(*done("merge-b1", "m1", "merger", DONE))
        self.assertEqual(self.dispatched(graph.decide(self.a)), ["pr-push-b1"])
        self.assertEqual([e["task"] for e in self.logged() if e.get("task", "").startswith("index-")], ["index-b1"])
        self.log(*done("pr-push-b1", "p1", "script", DONE), *passed("task-3", "a5"))
        self.assertEqual(self.dispatched(graph.decide(self.a)), ["merge-b2"])
        self.log(*done("merge-b2", "m2", "merger", DONE))
        self.assertEqual(self.dispatched(graph.decide(self.a)), ["pr-push-b2"])
        self.assertEqual([e["task"] for e in self.logged() if e.get("task", "").startswith("index-")], ["index-b2"])
