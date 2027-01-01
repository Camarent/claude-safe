import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import util, worktree_marks, worktree_merge
from tests.support.tmpdirs import tracked_tmpdir

SUBJECT = "feat(scripts): commit a mode-only change"


def git(d, *args):
    return subprocess.run(["git", "-C", d, *args], capture_output=True, text=True, check=False)


class CommitModeOnlyTest(unittest.TestCase):
    """`wt.py commit` commits a change that is only the file mode of a tracked file, and returns None when nothing changed."""

    def setUp(self):
        self.tmp = tracked_tmpdir()
        self.d = self.tmp.name
        git(self.d, "init")
        git(self.d, "config", "user.name", "T")
        git(self.d, "config", "user.email", "t@example.com")
        git(self.d, "config", "commit.gpgsign", "false")
        Path(self.d, "pipeline.local.json").write_text('{"docs_dir": "docs"}')
        Path(self.d, "run.txt").write_text("plain content\n")
        git(self.d, "add", "-A")
        git(self.d, "commit", "-q", "-m", "init")
        self.main = tracked_tmpdir()
        self.addCleanup(self.main.cleanup)
        brief_dir = Path(self.main.name, ".work", "s")
        brief_dir.mkdir(parents=True)
        Path(brief_dir, "t.md").write_text("Predicted paths: `run.txt`\n")
        patch = mock.patch.object(worktree_marks, "task_parts", return_value=(None, "job/x", [("", self.d, self.d)]))
        patch.start()
        self.addCleanup(patch.stop)
        patch_run_py = mock.patch.object(util, "run_py")
        patch_run_py.start()
        self.addCleanup(patch_run_py.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def mode_of(self, name):
        """The index mode of NAME in HEAD's tree, from git ls-files --stage."""
        return git(self.d, "ls-files", "--stage", "--", name).stdout.split()[0]

    def test_mode_only_change_is_committed(self):
        Path(self.d, "run.txt").chmod(0o755)
        sha = worktree_merge.commit(self.main.name, "s", "t", SUBJECT)["."]
        self.assertIsNotNone(sha)
        self.assertIn("mode change 100644 => 100755 run.txt", git(self.d, "show", "--summary", "--format=", "HEAD").stdout)
        self.assertEqual(self.mode_of("run.txt"), "100755")

    def test_mode_only_change_is_committed_when_file_mode_is_off(self):
        git(self.d, "config", "core.fileMode", "false")
        Path(self.d, "run.txt").chmod(0o755)
        sha = worktree_merge.commit(self.main.name, "s", "t", SUBJECT)["."]
        self.assertIsNotNone(sha)
        self.assertEqual(self.mode_of("run.txt"), "100755")

    def test_clean_job_returns_none(self):
        self.assertIsNone(worktree_merge.commit(self.main.name, "s", "t", SUBJECT)["."])

    def test_mode_line_reverts_only_change_returns_none(self):
        head_before = git(self.d, "rev-parse", "HEAD").stdout
        Path(self.main.name, ".work", "s", "t.md").write_text("Predicted paths: `run.txt`\nMode: run.txt 644\n")
        Path(self.d, "run.txt").chmod(0o755)
        self.assertIsNone(worktree_merge.commit(self.main.name, "s", "t", SUBJECT)["."])
        self.assertEqual(git(self.d, "rev-parse", "HEAD").stdout, head_before)
        self.assertEqual(self.mode_of("run.txt"), "100644")

    def test_content_and_mode_change_commits_both(self):
        Path(self.d, "run.txt").write_text("changed content\n")
        Path(self.d, "run.txt").chmod(0o755)
        self.assertIsNotNone(worktree_merge.commit(self.main.name, "s", "t", SUBJECT)["."])
        self.assertEqual(self.mode_of("run.txt"), "100755")
        self.assertIn("changed content", git(self.d, "show", "HEAD:run.txt").stdout)


if __name__ == "__main__":
    unittest.main()
