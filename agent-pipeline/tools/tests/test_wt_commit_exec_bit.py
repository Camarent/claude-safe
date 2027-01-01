import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import util, worktree_marks, worktree_merge
from tests.support.tmpdirs import tracked_tmpdir

SUBJECT = "feat(scripts): commit new scripts with the exec bit"


def git(d, *args):
    return subprocess.run(["git", "-C", d, *args], capture_output=True, text=True, check=False)


class CommitExecBitTest(unittest.TestCase):
    """`wt.py commit` sets the exec bit on a new predicted file that starts with a shebang; an existing file, or a file without a shebang, keeps its mode."""

    def setUp(self):
        self.tmp = tracked_tmpdir()
        self.d = self.tmp.name
        git(self.d, "init")
        git(self.d, "config", "user.name", "T")
        git(self.d, "config", "user.email", "t@example.com")
        git(self.d, "config", "commit.gpgsign", "false")
        Path(self.d, "pipeline.local.json").write_text('{"docs_dir": "docs"}')
        Path(self.d, "old.sh").write_text("#!/bin/sh\necho old\n")
        Path(self.d, "keep.txt").write_text("x")
        git(self.d, "add", "-A")
        git(self.d, "commit", "-q", "-m", "init")
        # the task brief lists the predicted paths; the exec bit only applies to those
        self.main = tracked_tmpdir()
        self.addCleanup(self.main.cleanup)
        brief_dir = Path(self.main.name, ".work", "s")
        brief_dir.mkdir(parents=True)
        Path(brief_dir, "t.md").write_text("Predicted paths: `new.sh`, `old.sh`, `plain.txt`\n")
        # the job worktree is the repo itself: commit() takes the (a_dir, stage, task) layout from _parts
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
        out = git(self.d, "ls-files", "--stage", "--", name).stdout.split()
        return out[0]

    def test_new_shebang_file_is_committed_executable(self):
        Path(self.d, "new.sh").write_text("#!/bin/sh\necho new\n")
        self.assertIsNotNone(worktree_merge.commit(self.main.name, "s", "t", SUBJECT)["."])
        self.assertEqual(self.mode_of("new.sh"), "100755")

    def test_changed_existing_shebang_file_keeps_base_mode(self):
        """An existing 644 shebang file stays 644 when its content changes: only a new file gets the exec bit from the shebang rule."""
        Path(self.d, "old.sh").write_text("#!/bin/sh\necho changed\n")
        self.assertIsNotNone(worktree_merge.commit(self.main.name, "s", "t", SUBJECT)["."])
        self.assertEqual(self.mode_of("old.sh"), "100644")

    def test_new_file_without_shebang_stays_plain(self):
        Path(self.d, "plain.txt").write_text("no shebang here\n")
        self.assertIsNotNone(worktree_merge.commit(self.main.name, "s", "t", SUBJECT)["."])
        self.assertEqual(self.mode_of("plain.txt"), "100644")

    def test_mode_line_drops_exec_bit_of_tracked_shebang_file(self):
        """A `Mode: <path> 644` brief line wins over the shebang rule, also when the shebang bit makes the index equal HEAD."""
        Path(self.d, "old.sh").chmod(0o755)
        git(self.d, "add", "-A")
        git(self.d, "commit", "-q", "-m", "mode")
        Path(self.d, "old.sh").chmod(0o644)
        brief = Path(self.main.name, ".work", "s", "t.md")
        brief.write_text(brief.read_text() + "Mode: old.sh 644\n")
        self.assertIsNotNone(worktree_merge.commit(self.main.name, "s", "t", SUBJECT)["."])
        self.assertEqual(self.mode_of("old.sh"), "100644")


if __name__ == "__main__":
    unittest.main()
