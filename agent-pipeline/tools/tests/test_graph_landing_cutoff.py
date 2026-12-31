"""Landing cutoff of graph.decide: once a LANDING_STEPS step is done, no wave or task dispatch runs against the landed stage."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import graph, graph_merge_fix, graph_merge_steps
from pipeline.configuration import DONE, LANDING_STEPS
from pipeline.steps_phase import step
from tests.support.graph_units import NOFLAGS, Base, done, ev, passed

NO_INDEX = NOFLAGS + " no-index"  # the index step is not under test
MERGE_W1, MERGE_W2 = "merge-b1", "merge-b2"  # wave merge step ids
PUSH_W1, RELEASE, CLEANUP = "pr-push-b1", "release", "branch-cleanup"  # steps that must wait for the wave merge
FINAL_STEPS = (PUSH_W1, LANDING_STEPS[1], RELEASE, CLEANUP)
PR_READY = "pr-ready"


class LandingCutoff(Base):
    def setUp(self):
        super().setUp()
        self.patch(graph_merge_steps, "_has_job_branches", return_value=True)

    def dispatch_ids(self, r):
        return [d["task"] for d in r.get("dispatches", [])]

    def skips(self):
        lines = (self.w / "orch.jsonl").read_text(encoding="utf-8").splitlines()
        return [e for e in map(json.loads, lines) if e["ev"] == "skip" and e["task"] == MERGE_W1]

    def test_landed_stage_asks_instead_of_dispatching_the_wave_merge(self):
        self.patch(graph, "_job_gone_ids", return_value=set())  # the job branches are still there
        self.tasks(NO_INDEX)
        self.log(*passed("task-1", "a1"), *done(LANDING_STEPS[1], "a3", "script"))
        self.patch(graph_merge_fix, "already_merged", return_value=False)  # git says: wave 1 not merged
        r = graph.decide(self.a)
        self.assertEqual(r["action"], "ask_main")
        self.assertNotIn("dispatches", r)
        self.assertIn("already landed", r["message"])
        self.assertIn("the stage branch is on master.", r["message"])
        self.assertIn(MERGE_W1, r["message"])

    def test_replayed_wave_stays_merged_after_its_branches_are_cleaned_up(self):
        gone = self.patch(graph, "_job_gone_ids", return_value=set())  # the job branches are still there
        self.tasks(NO_INDEX)
        self.log(*passed("task-1", "a1"), *passed("task-2", "a3"))
        already = self.patch(graph_merge_fix, "already_merged", return_value=True)
        graph.decide(self.a)  # first pass: the job branch is an ancestor, so the wave gets a durable skip
        self.assertEqual(len(self.skips()), 1)
        already.return_value = False  # later pass: squash merge and branch cleanup make git say "not merged"
        gone.return_value = {"task-1", "task-2"}
        r = graph.decide(self.a)
        self.assertFalse([t for t in self.dispatch_ids(r) if t.startswith("merge-")], r)

    def test_final_steps_wait_while_the_wave_merge_is_open(self):
        self.patch(graph, "_job_gone_ids", return_value=set())  # the job branches are still there
        self.tasks(NO_INDEX)
        self.log(*passed("task-1", "a1"), *passed("task-2", "a3"))
        self.patch(graph_merge_fix, "already_merged", return_value=False)
        r = graph.decide(self.a)
        self.assertEqual(self.dispatch_ids(r), [MERGE_W1])
        for sid in FINAL_STEPS:
            self.assertNotIn(sid, self.dispatch_ids(r))

    def test_master_merged_is_not_dispatched_while_pr_ready_is_blocked(self):
        self.tasks(NO_INDEX)
        self.log(*passed("task-1", "a1"), *passed("task-2", "a3"), ev("skip", MERGE_W1), ev("skip", MERGE_W2))
        self.patch(
            graph,
            "final_phases",
            return_value=[
                [step(PR_READY, "script", None, "gate", {DONE}, None, "local gate")],
                [step(LANDING_STEPS[1], "script", None, "merge", {DONE}, None, "squash merge")],
            ],
        )
        self.log(*done(PR_READY, "a5", "script", "BLOCKED"))
        r = graph.decide(self.a)
        self.assertEqual(r["action"], "ask_main")
        self.assertNotIn(LANDING_STEPS[1], self.dispatch_ids(r))


if __name__ == "__main__":
    unittest.main()
