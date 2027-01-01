"""The merge gate checks the CI workflows against the gates on the merged tree (merge_wave._gates_step -> _ci_drift_step)."""

import json
import os
import sys
import unittest
import unittest.mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import merge_wave
from pipeline import worktree, worktree_merge
from pipeline.configuration import DONE, MERGE_RED_MARK
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

T1 = "task-1"  # task ids; asserts use this name, not a literal (path-dependent check)
WORKFLOW = "jobs:\n  t:\n    steps:\n      - run: make build\n"


class CiDriftMergeTest(unittest.TestCase):
    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = unittest.mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.t = tracked_mkdtemp()
        self.m = f"{self.t}/main"
        os.makedirs(self.m)
        os.makedirs(f"{self.t}/.work/s")
        self.cfg = {"repo": "main", "branch_work": "dev", "worktrees": True, "gates": [{"name": "t", "cmd": "true"}]}
        self._cfg()
        git(self.m, "init", "-q", "-b", "dev")
        with open(f"{self.m}/f", "w") as f:
            f.write("x")
        git(self.m, "add", "f")
        git(self.m, "commit", "-qm", "i")
        with open(f"{self.t}/.work/s/{T1}.md", "w") as f:
            f.write("Predicted paths: src/x")

    def _cfg(self):
        with open(f"{self.t}/pipeline.local.json", "w") as f:
            json.dump(self.cfg, f)

    def _workflow(self, text=WORKFLOW):
        os.makedirs(f"{self.m}/.github/workflows", exist_ok=True)
        with open(f"{self.m}/.github/workflows/ci.yml", "w") as f:
            f.write(text)
        git(self.m, "add", ".github")
        git(self.m, "commit", "-qm", "ci")

    def _job(self):
        r = worktree.create(self.t, "s", T1)
        with open(f"{r['root']}/a", "w") as f:
            f.write(T1)
        worktree_merge.commit(self.t, "s", T1, "feat(x): add a")

    def test_a_workflow_run_line_no_gate_covers_is_red_and_removes_the_merged_branches(self):
        self._workflow()
        self._job()
        v, text = merge_wave.run(self.t, "s", [T1])
        self.assertEqual(v, "FAIL", text)
        self.assertIn(MERGE_RED_MARK, text)
        self.assertIn("ci-drift: CI runs `make build`", text)
        self.assertFalse(os.path.isdir(f"{self.t}/.wt/s/{T1}"))  # the work is on the stage branch: nothing left to block the driver
        self.assertTrue(os.path.isfile(f"{self.m}/a"))

    def test_no_workflows_merge_is_done(self):
        self._job()
        self.assertEqual(merge_wave.run(self.t, "s", [T1])[0], DONE)

    def test_ci_drift_false_disables_the_check(self):
        self._workflow()
        self.cfg["ci_drift"] = False
        self._cfg()
        self._job()
        self.assertEqual(merge_wave.run(self.t, "s", [T1])[0], DONE)

    def test_a_covered_or_ignored_workflow_line_is_done(self):
        self._workflow("jobs:\n  t:\n    steps:\n      - run: true\n      - run: make build\n")
        self.cfg["ci_drift_ignore"] = ["make build"]
        self._cfg()
        self._job()
        self.assertEqual(merge_wave.run(self.t, "s", [T1])[0], DONE)

    def test_no_gates_configured_skips_the_check(self):
        self._workflow()
        self.cfg["gates"] = []
        self._cfg()
        self._job()
        v, text = merge_wave.run(self.t, "s", [T1])
        self.assertEqual(v, DONE, text)
        self.assertNotIn("CI drift", text)
