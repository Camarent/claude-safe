"""pipeline.graph_merge_steps: a wave whose job branches are already in the work branch gets a durable skip event, so a later pass does not depend on git again."""

import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import graph_merge_fix, graph_merge_steps, pr_mode
from tests.support.tmpdirs import tracked_mkdtemp

TASKS = """| task | what | owner | price | review |
|---|---|---|---|---|
| task-1 | a | dev | 1 | wave W1, haiku |

## Graph
wave 1: task-1
flags: no-test no-audit no-retro no-push no-clean no-index
PRE-APPROVED: master merge
"""

MEMBERS = [{"id": "task-1"}]


def dev_done(task, i):
    return [
        {"ev": "dispatch", "task": task, "id": i, "agent": "dev", "role": "dev", "model": "haiku"},
        {"ev": "report", "task": task, "id": i, "role": "dev", "verdict": "DONE", "file": "f.md"},
    ]


class DurableSkip(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.d = tracked_mkdtemp()
        self.w = Path(self.d, ".work", "s")
        self.w.mkdir(parents=True)
        self.a = SimpleNamespace(stage="s", dir=self.d)
        for name, val in (("has_origin", True), ("pr_active", False), ("gh_down", False), ("direct_flow", True), ("sweep_active", False)):
            self.patch(pr_mode, name, return_value=val)
        Path(self.d, "pipeline.json").write_text(json.dumps({"gate": False, "testrun": False, "qualityrun": False, "worktrees": True}), encoding="utf-8")
        (self.w / "TASKS.md").write_text(TASKS, encoding="utf-8")
        self.log_path = self.w / "orch.jsonl"
        self.patch(graph_merge_steps, "_has_job_branches", return_value=True)
        self.patch(graph_merge_steps, "job_info", return_value={"branch": "job/t", "repos": {"main": "/p"}})
        self.run_phase = self.patch(graph_merge_steps, "run_phase", return_value={"action": "dispatch"})
        self.already = self.patch(graph_merge_fix, "already_merged", return_value=True)

    def patch(self, *a, **kw):
        p = mock.patch.object(*a, **kw)
        m = p.start()
        self.addCleanup(p.stop)
        return m

    def write_log(self, evs):
        self.log_path.write_text("".join(json.dumps(e) + "\n" for e in evs), encoding="utf-8")

    def read_log(self):
        return [json.loads(line) for line in self.log_path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def merge_wave(self, evs):
        return graph_merge_steps.merge_wave(self.a, evs, MEMBERS, "w1", 1)


class FirstPassSkip(DurableSkip):
    def test_first_pass_with_job_branch_ancestor_writes_skip(self):
        evs = dev_done("task-1", "a1")
        self.write_log(evs)
        self.assertIsNone(self.merge_wave(evs))
        skips = [e for e in self.read_log() if e["ev"] == "skip"]
        self.assertEqual(len(skips), 1)
        self.assertEqual(skips[0]["task"], "merge-w1")
        self.assertTrue(skips[0]["auto"])
        self.assertIn("ancestor", skips[0]["note"])
        self.run_phase.assert_not_called()


class BacklogPassSkip(DurableSkip):
    def test_backlog_pass_after_squash_merge_stays_skipped(self):
        evs = dev_done("task-1", "a1")
        self.write_log(evs)
        self.merge_wave(evs)  # first pass: git says merged, skip written
        self.already.return_value = False  # squash commit replaced the stage branch: git now says not merged
        self.run_phase.reset_mock()
        self.assertIsNone(self.merge_wave(self.read_log()))
        self.run_phase.assert_not_called()


class HistoryNoSkip(DurableSkip):
    def test_merge_step_with_history_writes_no_skip(self):
        evs = [*dev_done("task-1", "a1"), {"ev": "dispatch", "task": "merge-w1", "id": "m1", "agent": "script", "role": "script", "model": None}]
        self.write_log(evs)
        self.merge_wave(evs)
        self.assertEqual([e for e in self.read_log() if e["ev"] == "skip"], [])
