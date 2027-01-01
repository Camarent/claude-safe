import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import util, worktree_marks, worktree_merge
from tests.support.tmpdirs import tracked_tmpdir

SUBJECT = "feat(docs): keep the index out of the commit"
STALE = "stale\n"


def git(d, *args):
    return subprocess.run(["git", "-C", d, *args], capture_output=True, text=True, check=False)


class CommitLeavesDocsIndexAloneTest(unittest.TestCase):
    """`wt.py commit` commits the job's own changes only: a repo that keeps docs/INDEX.md keeps that file as it was, neither regenerated nor staged."""

    def setUp(self):
        self.tmp = tracked_tmpdir()
        self.d = self.tmp.name
        git(self.d, "init")
        git(self.d, "config", "user.name", "T")
        git(self.d, "config", "user.email", "t@example.com")
        git(self.d, "config", "commit.gpgsign", "false")
        Path(self.d, "pipeline.local.json").write_text('{"docs_dir": "docs"}')
        Path(self.d, "docs").mkdir()
        Path(self.d, "docs", "modules.txt").write_text("")
        Path(self.d, "docs", "INDEX.md").write_text(STALE)
        Path(self.d, "f.txt").write_text("x")
        git(self.d, "add", "-A")
        git(self.d, "commit", "-q", "-m", "init")
        # the job worktree is the repo itself: commit() takes the (a_dir, stage, task) layout from _parts
        patch = mock.patch.object(worktree_marks, "task_parts", return_value=(None, "job/x", [("", self.d, self.d)]))
        patch.start()
        self.addCleanup(patch.stop)
        patch_run_py = mock.patch.object(util, "run_py")
        self.run_py = patch_run_py.start()
        self.addCleanup(patch_run_py.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def committed(self):
        return git(self.d, "show", "--name-only", "--format=", "HEAD").stdout.split()

    def index_text(self):
        return Path(self.d, "docs", "INDEX.md").read_text()

    def test_stale_index_is_not_regenerated_or_committed(self):
        Path(self.d, "f.txt").write_text("changed")
        self.assertIsNotNone(worktree_merge.commit(self.d, "s", "t", SUBJECT)["."])
        self.assertEqual(self.committed(), ["f.txt"])
        self.assertEqual(self.index_text(), STALE)
        self.run_py.assert_not_called()

    def test_index_is_not_staged_when_nothing_else_changed(self):
        self.assertIsNone(worktree_merge.commit(self.d, "s", "t", SUBJECT)["."])
        self.assertEqual(git(self.d, "diff", "--cached", "--name-only").stdout, "")
        self.assertEqual(self.index_text(), STALE)
        self.run_py.assert_not_called()


if __name__ == "__main__":
    unittest.main()
