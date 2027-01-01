"""Manual steps (`ops-N` rows): `cs-plan manual-step` writes the row, its depends are checked, TASKS.md rewrites keep it, and the driver asks the lead
for it only once its depends are merged, while independent tasks go on and dependents wait for the skip."""

import argparse
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import cli_plan, graph, graph_batch, plan_check_stage, plan_files
from pipeline.configuration import EV_SKIP
from pipeline.graph_ready import GraphTask, startable
from pipeline.plan_files import PlanError
from pipeline.tasks import parse_tasks
from tests.support.tmpdirs import tracked_mkdtemp

STAGE_TASKS = "# Stage: s\nGoal: g\nGraph: depends\n\n## Tasks\n- task-1 a - review: task\n\n## Graph\nflags: no-merge no-test no-audit no-retro no-index no-push no-clean\n"


class StageBase(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.stage = Path(self.d, ".work", "s")
        self.stage.mkdir(parents=True)
        (self.stage / "TASKS.md").write_text(STAGE_TASKS, encoding="utf-8")
        self.a = argparse.Namespace(stage="s", dir=self.d)

    def manual(self, text, depends=""):
        return cli_plan.cmd_manual_step(argparse.Namespace(stage="s", dir=self.d, text=text, depends=depends))

    def tasks_md(self):
        return (self.stage / "TASKS.md").read_text(encoding="utf-8")


class ManualStepCommand(StageBase):
    def test_writes_ops_row_with_depends(self):
        self.assertEqual(self.manual("sign the release key", depends="task-1"), 0)
        self.assertIn("- ops-1 manual: sign the release key - depends: task-1\n", self.tasks_md())
        ops = [t for t in parse_tasks(str(self.stage / "TASKS.md")) if t["id"] == "ops-1"]
        self.assertEqual((ops[0]["manual"], ops[0]["depends"]), ("sign the release key", ["task-1"]))

    def test_row_without_depends_has_no_depends_tail(self):
        self.manual("check the mirror cert")
        self.assertIn("- ops-1 manual: check the mirror cert\n", self.tasks_md())

    def test_ids_count_up(self):
        self.manual("first")
        self.manual("second")
        self.assertIn("- ops-2 manual: second\n", self.tasks_md())

    def test_unknown_dependency_is_refused_and_file_kept(self):
        before = self.tasks_md()
        with self.assertRaises(PlanError):
            self.manual("sign", depends="task-9")
        self.assertEqual(self.tasks_md(), before)

    def test_text_must_be_one_line(self):
        with self.assertRaises(PlanError):
            self.manual("line one\nline two")

    def test_task_may_depend_on_ops_step(self):
        self.manual("sign")
        ents = plan_files.read_entries(str(self.stage))
        deps = cli_plan._known_deps(argparse.Namespace(depends="ops-1,1"), ents, str(self.stage))
        self.assertEqual(deps, ["ops-1", "task-1"])
        with self.assertRaises(PlanError):
            cli_plan._known_deps(argparse.Namespace(depends="ops-7"), ents, str(self.stage))

    def test_plan_check_accepts_the_row_and_a_task_that_depends_on_it(self):
        self.manual("sign")
        path = self.stage / "TASKS.md"
        path.write_text(self.tasks_md().replace("review: task\n", "review: task - depends: ops-1\n"), encoding="utf-8")
        _, probs = plan_check_stage.check_stage(str(self.stage), repo=self.d)
        self.assertEqual([p for p in probs if "ops-1" in p], [])

    def test_plan_check_still_reports_a_missing_manual_step(self):
        path = self.stage / "TASKS.md"
        path.write_text(self.tasks_md().replace("review: task\n", "review: task - depends: ops-7\n"), encoding="utf-8")
        _, probs = plan_check_stage.check_stage(str(self.stage), repo=self.d)
        self.assertIn("task-1: depends on missing ops-7", probs)


class OpsRowsKept(StageBase):
    def test_rewrite_keeps_ops_rows(self):
        self.manual("sign", depends="task-1")
        plan_files.write_tasks(str(self.stage), plan_files.read_entries(str(self.stage)))
        self.assertIn("- ops-1 manual: sign - depends: task-1\n", self.tasks_md())
        self.assertEqual(self.tasks_md().count("- task-1 a"), 1)

    def test_a_task_added_later_keeps_ops_rows(self):
        self.manual("sign")
        ents = plan_files.read_entries(str(self.stage))
        ents.append({"id": "task-2", "title": "b", "owner": "", "review": "", "type": "", "depends": []})
        plan_files.write_tasks(str(self.stage), ents)
        self.assertIn("- ops-1 manual: sign\n", self.tasks_md())

    def test_edit_task_may_depend_on_ops_step(self):
        self.manual("sign")
        self.write_task_2()
        cli_plan.cmd_edit_task(argparse.Namespace(stage="s", dir=self.d, id=2, depends="ops-1", field=[], value=[], drop_depends=""))
        task2 = [t for t in parse_tasks(str(self.stage / "TASKS.md")) if t["id"] == "task-2"]
        self.assertEqual(task2[0]["depends"], ["ops-1"])

    def test_edit_task_refuses_a_cycle_through_an_ops_step_and_keeps_file(self):
        self.manual("sign", depends="task-1")
        self.write_task_2()
        (self.stage / "task-1.md").write_text("# task-1\n", encoding="utf-8")
        cli_plan.cmd_edit_task(argparse.Namespace(stage="s", dir=self.d, id=2, depends="ops-1", field=[], value=[], drop_depends=""))
        before = self.tasks_md()
        for name, dep in (("direct", "ops-1"), ("through task-2", "task-2")):
            with self.subTest(name), self.assertRaisesRegex(PlanError, "cycle"):
                cli_plan.cmd_edit_task(argparse.Namespace(stage="s", dir=self.d, id=1, depends=dep, field=[], value=[], drop_depends=""))
            self.assertEqual(self.tasks_md(), before)

    def test_edit_task_refuses_unknown_ops_step_and_keeps_file(self):
        self.manual("sign")
        self.write_task_2()
        before = self.tasks_md()
        with self.assertRaises(PlanError):
            cli_plan.cmd_edit_task(argparse.Namespace(stage="s", dir=self.d, id=2, depends="ops-7", field=[], value=[], drop_depends=""))
        self.assertEqual(self.tasks_md(), before)

    def write_task_2(self):
        self.tasks_md_text = self.tasks_md().replace("- task-1 a - review: task\n", "- task-1 a - review: task\n- task-2 b - review: task\n")
        (self.stage / "TASKS.md").write_text(self.tasks_md_text, encoding="utf-8")
        (self.stage / "task-2.md").write_text("# task-2\n", encoding="utf-8")

    def test_manual_text_excludes_depends_tail(self):
        self.manual("sign the key", depends="task-1")
        ops = [t for t in parse_tasks(str(self.stage / "TASKS.md")) if t["id"] == "ops-1"]
        self.assertEqual(ops[0]["manual"], "sign the key")


def _batch(dispatches=(), asks=(), done=False):
    return SimpleNamespace(dispatches=list(dispatches), asks=list(asks), held=set(), done=done)


class LeadAskWaitsForDepends(unittest.TestCase):
    def setUp(self):
        self.a = SimpleNamespace(dir=".", stage="s")
        self.tasks = [
            {"id": "task-1", "wave": 1},
            {"id": "task-2", "wave": 1, "depends": ["ops-1"]},
            {"id": "ops-1", "wave": 1, "manual": "sign the key", "depends": ["task-1"]},
        ]

    def decide(self, merged, batch):
        with (
            mock.patch.object(graph, "dispatch_batch", return_value=batch),
            mock.patch.object(graph, "readiness_state", return_value=SimpleNamespace(merged=merged)),
        ):
            return graph._batch_dispatch(self.a, [], self.tasks, {}, 0, set(), None) or {}

    def test_before_the_dependency_merges_the_lead_is_not_asked(self):
        r = self.decide(set(), _batch())
        self.assertNotIn("ops-1", r["message"])

    def test_after_the_dependency_merges_the_lead_is_asked_once(self):
        r = self.decide({"task-1"}, _batch())
        self.assertEqual(r["action"], "ask_main")
        self.assertTrue(r["message"].startswith("needs-lead: manual step ops-1: sign the key."))
        self.assertIn("`orch.py skip --step ops-1`", r["message"])

    def test_independent_work_goes_on_while_the_step_waits(self):
        disp = {"task": "task-2", "action": "dispatch"}
        r = self.decide(set(), _batch(dispatches=[disp]))
        self.assertEqual(r, {"action": "dispatch", "dispatches": [disp]})

    def test_row_without_depends_is_asked_at_once(self):
        self.tasks = [{"id": "task-1", "wave": 1}, {"id": "ops-1", "wave": 1, "manual": "check the cert"}]
        r = self.decide(set(), _batch(done=True))
        self.assertTrue(r["message"].startswith("needs-lead: manual step ops-1: check the cert."))

    def test_manual_step_is_never_dispatched(self):
        self.assertEqual(graph_batch._eligible(self.tasks), {"task-1", "task-2"})

    def test_dependent_waits_for_the_skip_of_its_step(self):
        task = GraphTask("task-2", ("ops-1",))
        self.assertEqual(startable([task], set(), {"task-1"}, {}, 0), [])
        self.assertEqual(startable([task], set(), {"task-1", "ops-1"}, {}, 0), ["task-2"])

    def test_skip_event_of_the_step_merges_it(self):
        a = SimpleNamespace(dir=".", stage="s")
        st = graph_batch.state(a, [{"ev": EV_SKIP, "task": "ops-1"}], self.tasks, {"merge": False}, set())
        self.assertIn("ops-1", st.merged)
        self.assertIn("task-2", startable(st.graph, st.started, st.merged, {}, 0))


if __name__ == "__main__":
    unittest.main()
