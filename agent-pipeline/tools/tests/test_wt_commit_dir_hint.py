import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
import unittest.mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)  # tools dir must be on sys.path before the imports below
import wt
from tests.support.tmpdirs import tracked_mkdtemp


def sh(*cmd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *cmd], check=True, capture_output=True)


class CommitNoWorktreeHint(unittest.TestCase):
    """`wt.py commit` with no job worktree names the --dir fix (main repo) in its stderr message."""

    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = unittest.mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.t = tracked_mkdtemp()
        self.m = f"{self.t}/main"
        os.makedirs(f"{self.m}/workspace/c")
        os.makedirs(f"{self.t}/.work/s")
        with open(f"{self.t}/pipeline.local.json", "w") as f:
            json.dump({"repo": "main", "branch_work": "dev", "nested_repo_dir_prefix": "workspace/"}, f)
        for r in (self.m, f"{self.m}/workspace/c"):
            sh("-C", r, "init", "-q", "-b", "dev")
            with open(f"{r}/f", "w") as f:
                f.write("x")
            sh("-C", r, "add", "f")
            sh("-C", r, "commit", "-qm", "i")
        with open(f"{self.t}/.work/s/task-1.md", "w") as f:
            f.write("Predicted paths: src/x")

    def run_commit(self, task):
        buf, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
            wt.main(["commit", "--stage", "s", "--task", task, "--subject", "feat(x): add m", "--dir", self.t])
        return cm.exception.code, err.getvalue()

    def test_message_says_run_from_job_worktree_and_names_main_repo_dir(self):
        code, err = self.run_commit("task-9")
        self.assertEqual(code, 3)
        self.assertIn("may have run from inside the job worktree", err)
        self.assertIn("--dir <main repo>", err)

    def test_message_keeps_commit_in_place_hint(self):
        code, err = self.run_commit("task-9")
        self.assertEqual(code, 3)
        self.assertIn("worked in place? commit with commit.py", err)
