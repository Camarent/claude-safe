"""merge_wave retry: a task whose job branch is gone and whose content is already in the stage branch runs only the gate, no rebase; with the content not merged the removed branch still blocks."""

import json
import os
import subprocess
import sys
import unittest
import unittest.mock
from types import SimpleNamespace

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import merge_wave
from pipeline import graph, util, worktree, worktree_base, worktree_merge
from pipeline.configuration import DEV, DONE, EV_REPORT, ORCH_LOG, WORK_DIR
from tests.support.tmpdirs import tracked_mkdtemp

T1 = "task-1"


def sh(*cmd):
    subprocess.run(["git", *cmd], check=True, capture_output=True)


class RetryGateOnlyTest(unittest.TestCase):
    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = unittest.mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.t = tracked_mkdtemp()
        self.m = f"{self.t}/main"
        os.makedirs(self.m)
        os.makedirs(f"{self.t}/.work/s")
        cfg = {"repo": "main", "branch_work": "dev", "worktrees": True, "gates": [{"name": "t", "cmd": "true"}]}
        with open(f"{self.t}/pipeline.local.json", "w") as f:
            json.dump(cfg, f)
        sh("-C", self.m, "init", "-q", "-b", "dev")
        with open(f"{self.m}/f", "w") as f:
            f.write("x")
        sh("-C", self.m, "add", "f")
        sh("-C", self.m, "commit", "-qm", "i")
        with open(f"{self.t}/.work/s/{T1}.md", "w") as f:
            f.write("Predicted paths: src/x")

    def _job(self):
        """Task-1 job: one commit on its own branch, the worktree kept."""
        r = worktree.create(self.t, "s", T1)
        with open(f"{r['root']}/a", "w") as f:
            f.write(T1)
        worktree_merge.commit(self.t, "s", T1, "feat(x): add a")

    def _drop_branch(self):
        """Job branch deleted while the job worktree stays (detached, so git lets the branch go)."""
        _cfg, _repo, root, branch = worktree_base.layout(self.t, "s", T1)
        sh("-C", root, "checkout", "-q", "--detach")
        sh("-C", self.m, "branch", "-D", branch)

    def _runner(self, calls):
        def runner(argv, **_):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, "", "")

        return runner

    def test_branch_gone_and_content_merged_runs_the_gate_only(self):
        self._job()
        self.assertEqual(worktree_merge.merge(self.t, "s", T1)["."], "merged")  # content now on the stage branch
        self._drop_branch()
        calls: list[list[str]] = []
        v, text = merge_wave.run(self.t, "s", [T1], runner=self._runner(calls))
        self.assertEqual(v, "DONE", text)
        self.assertNotIn("rebased onto the stage branch", text)
        self.assertNotIn("conflict", text)
        self.assertTrue(calls, "the merge gate must still run")

    def test_settled_job_with_branch_kept_is_not_held_open(self):
        """graph: a settled job (content already merged) counts as job-gone, so the wave merge is not held open by it."""
        self._job()
        util.append_event(
            os.path.join(self.t, WORK_DIR, "s", ORCH_LOG), {"ev": EV_REPORT, "id": "r1", "task": T1, "role": DEV, "verdict": DONE}
        )  # a commit-less settled job needs its dev DONE report
        self.assertEqual(worktree_merge.merge(self.t, "s", T1)["."], "merged")
        a = SimpleNamespace(stage="s", dir=self.t)
        ev = sorted(graph.STARTED_EVENTS)[0]
        self.assertIn(T1, graph._job_gone_ids(a, [{"ev": ev, "task": T1}], [{"id": T1}]))

    def test_branch_gone_and_content_not_merged_still_blocks(self):  # decoy: the skip must not hide unmerged work
        self._job()
        self._drop_branch()
        calls: list[list[str]] = []
        v, text = merge_wave.run(self.t, "s", [T1], runner=self._runner(calls))
        self.assertNotEqual(v, "DONE", text)
        self.assertFalse(os.path.isfile(f"{self.m}/a"))


if __name__ == "__main__":
    unittest.main()
