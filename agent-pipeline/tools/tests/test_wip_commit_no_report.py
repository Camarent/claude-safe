"""A dev dispatch that ends with no report: its job worktree's work goes to the job branch as one WIP commit (tracked and untracked files)."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_orch, cli_orch_verdicts, driver
from pipeline.configuration.step_texts import WIP_SUBJECT
from pipeline.configuration.verdicts import DEV, REVIEWER

TASK = "task-1"
JOB_BRANCH = "job/stg-task-1"
DISPATCH = {"id": "a1", "agent": "dev", "role": DEV, "model": "haiku", "prompt": "p", "task": TASK}
IDENTITY = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class WipCommitNoReportTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        patcher = unittest.mock.patch.dict(os.environ, IDENTITY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.t = os.path.realpath(td.name)
        self.repo = os.path.join(self.t, "repo")
        os.mkdir(self.repo)
        _git(self.repo, "init", "-q")
        with open(os.path.join(self.repo, "tracked.txt"), "w", encoding="utf-8") as fh:
            fh.write("one\n")
        _git(self.repo, "add", "tracked.txt")
        _git(self.repo, "commit", "-q", "-m", "base")
        self.base = _git(self.repo, "rev-parse", "HEAD")
        _git(self.repo, "checkout", "-q", "-b", JOB_BRANCH)
        a_dir = os.path.join(self.t, "proj")
        os.makedirs(os.path.join(a_dir, ".wt", "stg"))
        with open(os.path.join(a_dir, ".wt", "stg", "manifest.json"), "w", encoding="utf-8") as fh:
            json.dump({TASK: {"branch": JOB_BRANCH, "base": self.base, "root": self.repo, "repos": {}}}, fh)
        self.w = os.path.join(a_dir, ".work", "stg")
        os.makedirs(self.w)
        self.log = os.path.join(self.w, "orch.jsonl")
        open(self.log, "w", encoding="utf-8").close()
        self.c = SimpleNamespace(dir=a_dir, stage="stg", w=self.w, log=self.log)

    def edit_worktree(self):
        """The dev's work in progress: one tracked edit and one new untracked file."""
        with open(os.path.join(self.repo, "tracked.txt"), "w", encoding="utf-8") as fh:
            fh.write("two\n")
        with open(os.path.join(self.repo, "new.txt"), "w", encoding="utf-8") as fh:
            fh.write("new\n")

    def run_dev(self, session_fn, dispatch=None):
        """One dev dispatch through run_one; SESSION_FN runs in place of the dev session (it gets the report path)."""
        with (
            unittest.mock.patch.object(driver, "_dev_session", session_fn),
            unittest.mock.patch.object(driver, "orch", lambda *a: {}),
        ):
            driver.run_one(self.c, dict(DISPATCH) if dispatch is None else dispatch)

    def next_dispatch(self):
        """The dispatch the driver gets from the orch next path: cmd_next prints it (only decide is stubbed)."""
        act = {"action": "dispatch", "dispatches": [dict(DISPATCH)]}
        with (
            unittest.mock.patch.object(cli_orch, "warm_index"),
            unittest.mock.patch.object(cli_orch, "decide", return_value=act),
            unittest.mock.patch.object(cli_orch, "jprint") as out,
        ):
            cli_orch.cmd_next(SimpleNamespace(dir=self.c.dir, stage=self.c.stage))
        (d,) = out.call_args.args[0]["dispatches"]
        return d

    def job_commits(self):
        return _git(self.repo, "log", "--format=%s", f"{self.base}..{JOB_BRANCH}").splitlines()

    def test_cut_dev_session_commits_tracked_and_untracked_as_wip(self):
        def cut(c, d, f, args, workers=None):
            self.edit_worktree()
            return {"error": True, "result": "wave: session timeout"}

        self.run_dev(cut)
        self.assertEqual(self.job_commits(), [WIP_SUBJECT.format(task=TASK)])
        self.assertTrue(self.job_commits()[0].startswith("wip(dev): "))
        self.assertEqual(sorted(_git(self.repo, "show", "--name-only", "--format=", "HEAD").split()), ["new.txt", "tracked.txt"])
        self.assertEqual(_git(self.repo, "status", "--porcelain"), "")

    def test_stopped_dev_session_commits_wip(self):
        def stopped(c, d, f, args, workers=None):
            self.edit_worktree()
            return {"stopped": True, "error": True, "result": "wave: driver stopped, session killed"}

        self.run_dev(stopped)
        self.assertEqual(self.job_commits(), [WIP_SUBJECT.format(task=TASK)])

    def test_next_dispatch_keeps_its_role_so_a_cut_dev_is_wip_committed(self):
        def cut(c, d, f, args, workers=None):
            self.edit_worktree()
            return {"error": True, "result": "wave: session timeout"}

        self.run_dev(cut, self.next_dispatch())
        self.assertEqual(self.job_commits(), [WIP_SUBJECT.format(task=TASK)])

    def test_reported_dispatch_makes_no_commit(self):
        def reported(c, d, f, args, workers=None):
            self.edit_worktree()
            with open(f, "w", encoding="utf-8") as fh:
                fh.write("VERDICT: DONE\n")
            return {"result": "VERDICT: DONE"}

        self.run_dev(reported)
        self.assertEqual(self.job_commits(), [])
        self.assertIn("new.txt", _git(self.repo, "status", "--porcelain"))

    def test_clean_worktree_makes_no_commit(self):
        self.run_dev(lambda c, d, f, args, workers=None: {"error": True, "result": "wave: session timeout"})
        self.assertEqual(self.job_commits(), [])

    def test_reviewer_is_never_wip_committed(self):
        self.edit_worktree()
        self.assertEqual(cli_orch_verdicts.wip_commit(self.c.dir, self.c.stage, {"role": REVIEWER, "task": TASK}), "")
        self.assertEqual(self.job_commits(), [])


if __name__ == "__main__":
    unittest.main()
