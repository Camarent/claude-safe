"""Dependency mode of the graph: a task starts when its dependencies are merged and its paths are free, not when its wave label comes up."""

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import graph, graph_batch, graph_merge_steps
from tests.support.tmpdirs import tracked_mkdtemp

HEAD = "| task | what | owner | price | review |\n|---|---|---|---|---|\n"
FLAGS = "no-test no-audit no-retro no-index no-push no-clean"  # merge on: the wave merges are gates
ROWS = (
    "| task-1 | a | dev | 1 | wave W1, haiku |\n"
    "| task-2 | b Depends: task-1 | dev | 1 | wave W2, haiku |\n"
    "| task-3 | c Depends: task-1 | dev | 1 | wave W3, haiku |\n"
)
GRAPH = "wave 1: task-1 | wave 2: task-2 | wave 3: task-3"
A, B, C = "task-1", "task-2", "task-3"


class ReadinessDispatch(unittest.TestCase):
    def setUp(self):
        self.d = Path(tracked_mkdtemp())
        self.w = self.d / ".work" / "s"
        self.w.mkdir(parents=True)
        self.a = SimpleNamespace(dir=str(self.d), stage="s")
        self.evs: list = []
        self.write(HEAD + ROWS + "\n## Graph\n" + GRAPH + f"\nflags: {FLAGS}\nPRE-APPROVED: master merge\n", {})

    def write(self, tasks_md, paths_by_task, cap=None):
        (self.w / "TASKS.md").write_text(tasks_md, encoding="utf-8")
        for tid, path in paths_by_task.items():
            (self.w / f"{tid}.md").write_text(f"Predicted paths: {path}\n", encoding="utf-8")
        settings = {"gate": False, "testrun": False, "qualityrun": False}
        if cap is not None:
            settings["max_parallel_tasks"] = cap
        (self.d / "pipeline.json").write_text(json.dumps(settings), encoding="utf-8")

    def log(self, *events):
        self.evs.extend(events)
        (self.w / "orch.jsonl").write_text("".join(json.dumps(e) + "\n" for e in self.evs), encoding="utf-8")

    def dev_done(self, t, n):
        self.log(
            {"ev": "dispatch", "task": t, "id": f"a{n}", "agent": "dev", "role": "dev", "model": "haiku", "why": None},
            {"ev": "report", "task": t, "id": f"a{n}", "role": "dev", "verdict": "DONE", "file": "d.md"},
        )

    def passed(self, t, n):
        self.dev_done(t, n)
        self.log(
            {"ev": "dispatch", "task": t, "id": f"b{n}", "agent": "reviewer", "role": "reviewer", "model": "haiku", "why": None},
            {"ev": "report", "task": t, "id": f"b{n}", "role": "reviewer", "verdict": "PASS", "file": "r.md"},
        )

    def merged_w1(self):
        self.log(
            {"ev": "dispatch", "task": "merge-w1", "id": "m1", "role": "merge", "agent": "script", "model": None, "why": None},
            {"ev": "report", "task": "merge-w1", "id": "m1", "role": "merge", "verdict": "DONE", "file": "m.md"},
        )

    def dispatched(self, r):
        return sorted(d["task"] for d in r.get("dispatches", []))

    def test_b_open_does_not_hold_c_after_wave_one_merged(self):
        self.passed(A, 1)
        self.merged_w1()
        self.dev_done(B, 2)  # B dev done, its review not yet passed: B stays open
        with mock.patch.object(graph_merge_steps, "run_index", return_value=0):
            r = graph.decide(self.a)
        self.assertIn(C, self.dispatched(r))  # C depends on A only: the replay does not wait for B

    def test_wave_three_merge_waits_for_c_review(self):
        self.passed(A, 1)
        self.merged_w1()
        self.dev_done(C, 2)  # C dev done, no reviewer PASS yet
        with mock.patch.object(graph_merge_steps, "run_index", return_value=0):
            r = graph.decide(self.a)
        self.assertEqual(r["action"], "dispatch")
        self.assertNotIn("merge-w3", self.dispatched(r))
        self.assertIn(C, self.dispatched(r))  # the reviewer of C goes next

    def test_task_sharing_a_path_with_an_open_task_waits(self):
        self.write(HEAD + ROWS + "\n## Graph\n" + GRAPH + f"\nflags: {FLAGS}\nPRE-APPROVED: master merge\n", {B: "shared/x.py", C: "shared/x.py"})
        self.passed(A, 1)
        self.merged_w1()
        self.dev_done(B, 2)
        with mock.patch.object(graph_merge_steps, "run_index", return_value=0):
            r = graph.decide(self.a)
        self.assertEqual(self.dispatched(r), [B])  # B's review only; C shares its path and waits

    def test_cap_of_one_gives_one_dispatch_per_batch(self):
        self.write(HEAD + ROWS + "\n## Graph\n" + GRAPH + f"\nflags: {FLAGS}\nPRE-APPROVED: master merge\n", {}, cap=1)
        self.passed(A, 1)
        self.merged_w1()
        with mock.patch.object(graph_merge_steps, "run_index", return_value=0):
            r = graph.decide(self.a)
        self.assertEqual(len(r["dispatches"]), 1)
        self.assertEqual([d["id"] for d in r["dispatches"]], ["a4"])  # ids continue after the 3 dispatches already logged


class MergeOffWorktree(unittest.TestCase):
    """Merge off in worktree mode: a passed task still holds work until its job branch is gone or tasks_merged, so its dependent waits."""

    def setUp(self):
        self.d = Path(tracked_mkdtemp())
        self.w = self.d / ".work" / "s"
        self.w.mkdir(parents=True)
        self.a = SimpleNamespace(dir=str(self.d), stage="s")
        self.evs: list = []
        self.write(HEAD + ROWS + "\n## Graph\n" + GRAPH + f"\nflags: no-merge {FLAGS}\nPRE-APPROVED: master merge\n")
        self.log({"ev": "dispatch", "task": A, "id": "a1", "agent": "dev", "role": "dev", "model": "haiku", "why": None})
        self.log({"ev": "report", "task": A, "id": "a1", "role": "dev", "verdict": "DONE", "file": "d.md"})
        self.log({"ev": "dispatch", "task": A, "id": "b1", "agent": "reviewer", "role": "reviewer", "model": "haiku", "why": None})
        self.log({"ev": "report", "task": A, "id": "b1", "role": "reviewer", "verdict": "PASS", "file": "r.md"})

    def write(self, tasks_md):
        (self.w / "TASKS.md").write_text(tasks_md, encoding="utf-8")
        (self.d / "pipeline.json").write_text(json.dumps({"gate": False, "testrun": False, "qualityrun": False, "worktrees": True}), encoding="utf-8")

    def log(self, event):
        self.evs.append(event)
        (self.w / "orch.jsonl").write_text("".join(json.dumps(e) + "\n" for e in self.evs), encoding="utf-8")

    def decide(self, job_branch_present, merged):
        """A passed task A with its job branch still present (or gone) and tasks_merged answering merged."""
        job = {"branch": "job/s-task-1", "base": "main", "root": str(self.d), "repos": []} if job_branch_present else None
        with (
            mock.patch.object(graph, "job_info", return_value=job),
            mock.patch.object(graph_batch, "tasks_merged", return_value=merged),
            mock.patch.object(graph_merge_steps, "run_index", return_value=0),
        ):
            return graph.decide(self.a)

    def test_passed_task_with_work_in_its_job_branch_holds_its_dependent(self):
        r = self.decide(job_branch_present=True, merged=False)
        self.assertNotIn(B, [d["task"] for d in r.get("dispatches", [])])  # A's work is not in the stage branch yet

    def test_passed_task_whose_work_is_merged_releases_its_dependent(self):
        r = self.decide(job_branch_present=True, merged=True)
        self.assertIn(B, [d["task"] for d in r.get("dispatches", [])])

    def test_passed_task_with_job_branch_gone_releases_its_dependent(self):
        r = self.decide(job_branch_present=False, merged=False)
        self.assertIn(B, [d["task"] for d in r.get("dispatches", [])])


class AllManualWave(unittest.TestCase):
    """A wave whose only task is manual has no merge to wait for: once its manual step is skipped the stage finishes."""

    def setUp(self):
        self.d = Path(tracked_mkdtemp())
        self.a = SimpleNamespace(dir=str(self.d), stage="s")
        self.tasks = [
            {"id": A, "wave": 1},
            {"id": "ops", "wave": 2, "manual": "rotate the key"},
            {"id": C, "wave": 3, "depends": [A]},
        ]
        self.flags = {"merge": True, "index": False}
        self.evs: list = []

    def log(self, *events):
        self.evs.extend(events)

    def passed(self, t, n):
        self.log(
            {"ev": "dispatch", "task": t, "id": f"a{n}", "agent": "dev", "role": "dev", "model": "haiku", "why": None},
            {"ev": "report", "task": t, "id": f"a{n}", "role": "dev", "verdict": "DONE", "file": "d.md"},
            {"ev": "dispatch", "task": t, "id": f"b{n}", "agent": "reviewer", "role": "reviewer", "model": "haiku", "why": None},
            {"ev": "report", "task": t, "id": f"b{n}", "role": "reviewer", "verdict": "PASS", "file": "r.md"},
        )

    def merged(self, wave, n):
        self.log(
            {"ev": "dispatch", "task": f"merge-w{wave}", "id": f"m{n}", "role": "merge", "agent": "script", "model": None, "why": None},
            {"ev": "report", "task": f"merge-w{wave}", "id": f"m{n}", "role": "merge", "verdict": "DONE", "file": "m.md"},
        )

    def test_all_manual_wave_is_skipped_and_the_stage_finishes(self):
        self.passed(A, 1)
        self.merged(1, 1)
        self.passed(C, 2)
        self.merged(3, 2)
        self.log({"ev": "skip", "task": "ops", "id": "s1"})
        with mock.patch.object(graph, "_job_gone_ids", return_value=set()):
            r = graph._run_waves(self.a, self.evs, self.tasks, self.flags, 3)
        self.assertIsNone(r)  # wave 2 has no merge: nothing is open, the stage moves on to its final steps


if __name__ == "__main__":
    unittest.main()
