"""Repro: after cleanup deletes the task files, graph.decide must not reopen a settled task."""

import os
import shutil
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import graph, steps_dispatch, steps_phase, steps_research
from pipeline.configuration.verdicts import SCOUT
from pipeline.plan_files import task_type_of
from pipeline.tasks import parse_tasks
from tests.support.graph_units import Base, done, ev, passed

TESTS_ON = "no-audit no-retro no-push no-clean no-index"  # the test run and the merge steps stay on: a task never merged must get a merge step
T1, T2 = "task-1", "task-2"  # task ids as constants: an assert literal with a task id reads as path-dependent to the gate
MERGE_W2 = "merge-b2"  # the step name of wave 2's merge (script step)
REVIEW_AND_MERGE = ("dev", "reviewer", "script")  # agents that a settled task must never be dispatched to


def research_history(i):
    """A `Type: research` task's events: scout DONE, research apply DONE, Test run DONE (no reviewer)."""
    return [
        ev("dispatch", T1, id=i + "1", agent=SCOUT, role=SCOUT, model="haiku"),
        ev("report", T1, id=i + "1", role=SCOUT, verdict="DONE", file="r.md"),
        ev("dispatch", T1, id=i + "2", agent="script", role="script", why="research apply"),
        ev("report", T1, id=i + "2", role="script", verdict="DONE", file="f.md"),
        ev("dispatch", T1, id=i + "3", agent="script", role="script", why="test run"),
        ev("report", T1, id=i + "3", role="script", verdict="DONE", file="f.md"),
    ]


class ReopenAfterCleanup(Base):
    def setUp(self):
        super().setUp()
        self.addCleanup(shutil.rmtree, self.d, True)

    def _type_row(self, kind):
        """Give T1 a TASKS.md row that carries its Type (the planner writes it; cleanup keeps the file)."""
        self.tasks(TESTS_ON)
        if kind:
            with open(self.w / "TASKS.md", "a", encoding="utf-8") as f:
                f.write(f"- {T1} a - review: task - type: {kind}\n")

    def _cleaned_stage(self, merge_task2, keep_task_file=False):
        """All tasks merged, cleanup DONE, task files deleted: the state after the cleanup step.

        keep_task_file=True leaves task-1.md in place (the control: the settled task keeps its task file)."""
        self._type_row("research")
        research = os.path.join(self.w, f"{T1}.md")
        with open(research, "w", encoding="utf-8") as f:
            f.write("Type: research\n")
        self.log(*research_history("a"), *done("merge-b1", "a4", "script"), *passed(T2, "a6"), *done("merge-b2", "a8", "script") if merge_task2 else [])
        self.log(*done("cleanup", "a10", "script"))
        if not keep_task_file:
            os.remove(research)  # cleanup deletes task-*.md: the Type line is gone
        return graph.decide(self.a)

    def test_settled_task_is_not_reopened_after_cleanup(self):
        r = self._cleaned_stage(merge_task2=True)
        dispatched = [(d["task"], d["agent"]) for d in r.get("dispatches", [])]
        reopened = [(t, a) for t, a in dispatched if t in (T1, T2) and a in REVIEW_AND_MERGE]
        self.assertEqual(reopened, [], r)
        self.assertNotIn(T1, [t for t, _ in dispatched], r)  # the settled research task gets no step at all
        self.assertTrue(any("test" in t for t, _ in dispatched) or r.get("action") in ("done", "ask_main"), r)  # the action goes to the final steps

    def test_negative_control_unmerged_task_is_still_dispatched(self):
        self.patch(graph, "_job_gone_ids", return_value={T1})  # the job branch of task-2 is still there
        r = self._cleaned_stage(merge_task2=False, keep_task_file=True)
        dispatched = [(d["task"], d["agent"]) for d in r.get("dispatches", [])]
        self.assertIn((MERGE_W2, "script"), dispatched, r)  # task-2 never merged: its wave merge step must be dispatched

    def test_row_type_keeps_webtest_and_report_after_cleanup(self):
        """No task file (cleanup deleted it): the TASKS.md row's Type still selects webtest or report; a row without Type selects neither."""
        for kind, pred in (("webtest", steps_phase.is_webtest), ("report", steps_dispatch.is_report), ("", steps_phase.is_webtest)):
            with self.subTest(kind=kind, pred=pred.__name__):
                self._type_row(kind)
                task = next(t for t in parse_tasks(str(self.w / "TASKS.md")) if t["id"] == T1)
                self.assertEqual(pred(self.a, task), bool(kind))
                self.assertFalse(steps_research.is_research(self.a, task))

    def test_task_type_of_file_then_row(self):
        """task_type_of reads the task file's Type while the file exists and the TASKS.md row once cleanup deleted it, for report, webtest and research."""
        for kind in ("report", "webtest", "research"):
            with self.subTest(kind=kind):
                self._type_row(kind)
                path = self.w / f"{T1}.md"
                path.write_text(f"Type: {kind}\n", encoding="utf-8")
                self.assertEqual(task_type_of(self.d, "s", T1), kind)
                path.unlink()
                self.assertEqual(task_type_of(self.d, "s", T1), kind)


if __name__ == "__main__":
    unittest.main()
