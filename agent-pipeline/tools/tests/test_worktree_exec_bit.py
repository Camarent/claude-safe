import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import util, worktree_base, worktree_marks, worktree_merge
from pipeline.cli_orch_verdicts import wip_commit
from pipeline.configuration.verdicts import DEV
from tests.support.tmpdirs import tracked_tmpdir

STAGE = "s"
TASK = "t"
SUBJECT = "feat(scripts): commit predicted scripts with the exec bit"


def git(d, *args):
    return subprocess.run(["git", "-C", d, *args], capture_output=True, text=True, check=False)


class ExecBitTest(unittest.TestCase):
    """The dev commit gives a predicted shebang file the exec bit, leaves other files alone, and a pure mode change of a predicted path is not dirty."""

    def setUp(self):
        self.tmp = tracked_tmpdir()
        self.d = self.tmp.name
        self.main = tracked_tmpdir()
        self.a_dir = self.main.name
        git(self.d, "init")
        git(self.d, "config", "user.name", "T")
        git(self.d, "config", "user.email", "t@example.com")
        git(self.d, "config", "commit.gpgsign", "false")
        Path(self.d, "old.sh").write_text("#!/bin/sh\necho old\n")
        Path(self.d, "other.sh").write_text("#!/bin/sh\necho other\n")
        git(self.d, "add", "-A")
        git(self.d, "commit", "-q", "-m", "init")
        brief_dir = Path(self.a_dir, ".work", STAGE)
        brief_dir.mkdir(parents=True)
        Path(brief_dir, f"{TASK}.md").write_text("Predicted paths: `new.sh`, `old.sh`, `notes.txt`\n")
        # the job worktree is the repo itself: commit() takes the (a_dir, stage, task) layout from _parts
        patch = mock.patch.object(worktree_marks, "task_parts", return_value=(None, "job/x", [("", self.d, self.d)]))
        patch.start()
        self.addCleanup(patch.stop)
        patch_run_py = mock.patch.object(util, "run_py")
        patch_run_py.start()
        self.addCleanup(patch_run_py.stop)

    def tearDown(self):
        self.tmp.cleanup()
        self.main.cleanup()

    def mode_of(self, name):
        """The index mode of NAME in HEAD's tree, from git ls-files --stage."""
        return git(self.d, "ls-files", "--stage", "--", name).stdout.split()[0]

    def commits(self):
        return git(self.d, "rev-list", "--count", "HEAD").stdout.strip()

    def test_predicted_new_shebang_file_is_committed_executable(self):
        Path(self.d, "new.sh").write_text("#!/bin/sh\necho new\n")
        self.assertIsNotNone(worktree_merge.commit(self.a_dir, STAGE, TASK, SUBJECT)["."])
        self.assertEqual(self.mode_of("new.sh"), "100755")

    def test_predicted_changed_existing_shebang_file_keeps_base_mode(self):
        Path(self.d, "old.sh").write_text("#!/bin/sh\necho changed\n")
        self.assertIsNotNone(worktree_merge.commit(self.a_dir, STAGE, TASK, SUBJECT)["."])
        self.assertEqual(self.mode_of("old.sh"), "100644")

    def test_predicted_text_file_stays_plain(self):
        Path(self.d, "notes.txt").write_text("no shebang here\n")
        self.assertIsNotNone(worktree_merge.commit(self.a_dir, STAGE, TASK, SUBJECT)["."])
        self.assertEqual(self.mode_of("notes.txt"), "100644")

    def test_shebang_file_outside_predicted_paths_stays_plain(self):
        Path(self.d, "other.sh").write_text("#!/bin/sh\necho other changed\n")
        self.assertIsNotNone(worktree_merge.commit(self.a_dir, STAGE, TASK, SUBJECT)["."])
        self.assertEqual(self.mode_of("other.sh"), "100644")

    def test_mode_only_change_of_predicted_path_is_not_dirty(self):
        os.chmod(Path(self.d, "old.sh"), 0o755)
        before = self.commits()
        with mock.patch.object(worktree_base, "live_job", return_value={"root": self.d}):
            subject = wip_commit(self.a_dir, STAGE, {"role": DEV, "task": TASK})
        self.assertEqual(subject, "")
        self.assertEqual(self.commits(), before)

    def test_content_change_of_predicted_path_is_dirty(self):
        Path(self.d, "old.sh").write_text("#!/bin/sh\necho changed\n")
        with mock.patch.object(worktree_base, "live_job", return_value={"root": self.d}):
            subject = wip_commit(self.a_dir, STAGE, {"role": DEV, "task": TASK})
        self.assertNotEqual(subject, "")

    def test_mode_only_change_outside_predicted_paths_is_dirty(self):
        os.chmod(Path(self.d, "other.sh"), 0o755)
        with mock.patch.object(worktree_base, "live_job", return_value={"root": self.d}):
            subject = wip_commit(self.a_dir, STAGE, {"role": DEV, "task": TASK})
        self.assertNotEqual(subject, "")


if __name__ == "__main__":
    unittest.main()
