"""A blocked report task that gains a dependency on a fix task is held until the fix task is merged, then dispatched again under its own id."""

import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_orch, cli_plan, graph, graph_batch
from tests.isolated import isolate_cwd
from tests.support.tmpdirs import tracked_mkdtemp

FLAGS = "no-merge no-test no-audit no-retro no-index no-push no-clean"
REPORT, FIX = "task-1", "task-2"  # task ids: asserts use these names, not literals


class BlockedReportDepends(unittest.TestCase):
    def setUp(self):
        isolate_cwd(self)
        self.d = tracked_mkdtemp()
        subprocess.run(["git", "-C", self.d, "init", "-q"], check=True)  # plan check wants Predicted paths inside a git repo
        self.w = Path(self.d, ".work", "s")
        Path(self.d, "pipeline.json").write_text(
            json.dumps({"gate": False, "testrun": False, "qualityrun": False, "worktrees": True}), encoding="utf-8"
        )  # worktree mode: a merged task is one whose job is gone
        self.a = SimpleNamespace(dir=self.d, stage="s")
        self.p("stage-init", "--stage", "s", "--goal", "g", "--flags", FLAGS)
        self.p("task", "--stage", "s", "--id", "1", "--title", "Report", "--type", "report", "--paths", "a/x.md", "--test", "echo ok", "--done", "ok")
        self.log(
            {"ev": "dispatch", "task": REPORT, "id": "a1", "agent": "dev", "role": "dev", "model": "haiku", "why": None},
            {"ev": "report", "task": REPORT, "id": "a1", "role": "dev", "verdict": "BLOCKED", "file": "d.md"},
        )

    def p(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli_plan.main([*argv, "--dir", self.d])
        return rc, out.getvalue(), err.getvalue()

    def written(self):
        return [json.loads(x) for x in (self.w / "orch.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]

    def log(self, *events):
        evs = [*self.written(), *events] if (self.w / "orch.jsonl").exists() else list(events)
        (self.w / "orch.jsonl").write_text("".join(json.dumps(e) + "\n" for e in evs), encoding="utf-8")

    def fix_done(self):
        self.log(
            {"ev": "dispatch", "task": FIX, "id": "a2", "agent": "dev", "role": "dev", "model": "haiku", "why": None},
            {"ev": "report", "task": FIX, "id": "a2", "role": "dev", "verdict": "DONE", "file": "f.md"},
            {"ev": "dispatch", "task": FIX, "id": "b2", "agent": "reviewer", "role": "reviewer", "model": "haiku", "why": None},
            {"ev": "report", "task": FIX, "id": "b2", "role": "reviewer", "verdict": "PASS", "file": "r.md"},
        )

    def test_report_held_by_fix_task_then_dispatched_again(self):
        self.p("task", "--stage", "s", "--id", "2", "--title", "Fix", "--paths", "a/y.py", "--test", "echo ok", "--done", "ok")
        rc, _, err = self.p("edit-task", "--stage", "s", "--id", "1", "--depends", "2")
        self.assertEqual(rc, 0, err)
        bullet = next(line for line in (self.w / "TASKS.md").read_text(encoding="utf-8").splitlines() if line.startswith(f"- {REPORT} "))
        self.assertIn(f"- depends: {FIX}", bullet)  # edit-task wrote the depends into the TASKS.md bullet
        cli_orch.cmd_reset(SimpleNamespace(cmd="retry", stage="s", dir=self.d, step=REPORT, note="", from_step=""))
        self.assertEqual(self.written()[-1]["ev"], "retry")
        self.fix_done()
        r = self.decide(merged=False)
        self.assertNotIn(REPORT, [d["task"] for d in r.get("dispatches", [])], r)  # held: the fix task is not merged
        r = self.decide(merged=True)
        self.assertEqual([d["task"] for d in r.get("dispatches", [])], [REPORT])  # same id, dispatched again once merged

    def decide(self, merged):
        """-> graph.decide in worktree mode, the job of every task present; the fix task counts as merged when MERGED."""
        with (
            mock.patch.object(graph, "job_info", return_value={"root": "x"}),
            mock.patch.object(graph, "tasks_merged", return_value=merged),
            mock.patch.object(graph_batch, "tasks_merged", return_value=merged),
        ):
            return graph.decide(self.a)


if __name__ == "__main__":
    unittest.main()
