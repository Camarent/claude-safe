import os
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import steps, steps_review, worktree_base, worktree_marks, worktree_repair
from pipeline.configuration import work_branch
from pipeline.configuration.verdicts import DONE
from tests.support.tmpdirs import tracked_tmpdir

STAGE = "s"
TASK = "t"


def git(d, *args):
    return subprocess.run(["git", "-C", d, *args], capture_output=True, text=True, check=False)


class RepairModeChangesTest(unittest.TestCase):
    """A dev's committed exec-bit flip is undone (index and disk) for a file the brief does not keep executable; a brief Mode line keeps its bit, a predicted shebang file does not."""

    def setUp(self):
        self.tmp = tracked_tmpdir()
        self.d = self.tmp.name
        self.main = tracked_tmpdir()
        self.a_dir = self.main.name
        git(self.d, "init")
        git(self.d, "config", "user.name", "T")
        git(self.d, "config", "user.email", "t@example.com")
        git(self.d, "config", "commit.gpgsign", "false")
        Path(self.d, "tool.sh").write_text("echo tool\n")
        Path(self.d, "run.sh").write_text("#!/bin/sh\necho run\n")
        Path(self.d, "keep.sh").write_text("echo keep\n")
        git(self.d, "add", "-A")
        git(self.d, "commit", "-q", "-m", "init")
        # the stage branch is the base the job diff is taken against
        self.base = work_branch({}, STAGE)
        git(self.d, "branch", self.base, "HEAD")
        brief_dir = Path(self.a_dir, ".work", STAGE)
        brief_dir.mkdir(parents=True)
        Path(brief_dir, f"{TASK}.md").write_text("Predicted paths: `run.sh`\nMode: keep.sh 755\n")
        # the job worktree is the repo itself, one repo at the workspace root
        patch = mock.patch.object(worktree_marks, "task_parts", return_value=({}, "job/x", [("", self.d, self.d)]))
        patch.start()
        self.addCleanup(patch.stop)
        # the dev flips the exec bit on all three files and commits it
        for name in ("tool.sh", "run.sh", "keep.sh"):
            os.chmod(os.path.join(self.d, name), 0o755)
        git(self.d, "add", "-A")
        git(self.d, "commit", "-q", "-m", "dev: flip modes")

    def tearDown(self):
        self.tmp.cleanup()
        self.main.cleanup()

    def mode_of(self, name):
        """The index mode of NAME, from git ls-files --stage."""
        return git(self.d, "ls-files", "--stage", "--", name).stdout.split()[0]

    def disk_exec(self, name):
        return bool(os.stat(os.path.join(self.d, name)).st_mode & 0o111)

    def test_flip_undone_brief_kept(self):
        fixed = worktree_repair.repair_mode_changes(self.a_dir, STAGE, TASK)
        self.assertEqual(fixed, ["run.sh", "tool.sh"])
        self.assertEqual(self.mode_of("tool.sh"), "100644")  # the index, not only the disk
        self.assertFalse(self.disk_exec("tool.sh"))
        self.assertEqual(self.mode_of("keep.sh"), "100755")  # decoy: a Mode line keeps its bit
        self.assertTrue(self.disk_exec("keep.sh"))
        self.assertEqual(self.mode_of("run.sh"), "100644")  # an existing predicted shebang file is not kept: the flip is undone
        self.assertFalse(self.disk_exec("run.sh"))

    def test_clean_job_untouched(self):
        git(self.d, "branch", "-f", self.base, "HEAD")  # the base now has the flip: nothing to undo
        self.assertEqual(worktree_repair.repair_mode_changes(self.a_dir, STAGE, TASK), [])
        self.assertEqual(self.mode_of("tool.sh"), "100755")


class MissingPathRepairTest(unittest.TestCase):
    """A file the dev removes after the job diff was read is skipped: the call returns the other flipped file and does not raise."""

    def setUp(self):
        self.tmp = tracked_tmpdir()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.main = tracked_tmpdir()
        self.addCleanup(self.main.cleanup)
        self.a_dir = self.main.name
        git(self.d, "init")
        git(self.d, "config", "user.name", "T")
        git(self.d, "config", "user.email", "t@example.com")
        git(self.d, "config", "commit.gpgsign", "false")
        Path(self.d, "a.sh").write_text("echo a\n")
        Path(self.d, "b.sh").write_text("echo b\n")
        git(self.d, "add", "-A")
        git(self.d, "commit", "-q", "-m", "init")
        self.base = work_branch({}, STAGE)
        git(self.d, "branch", self.base, "HEAD")
        for name in ("a.sh", "b.sh"):
            os.chmod(os.path.join(self.d, name), 0o755)
        git(self.d, "add", "-A")
        git(self.d, "commit", "-q", "-m", "dev: flip modes")
        patch = mock.patch.object(worktree_marks, "task_parts", return_value=({}, "job/x", [("", self.d, self.d)]))
        patch.start()
        self.addCleanup(patch.stop)
        # the dev removes A right after the job diff is read, before the repair reaches it
        real_git = worktree_base.git

        def git_then_remove_a(w, *args, **kw):
            out = real_git(w, *args, **kw)
            if args[:2] == ("diff", "--summary"):
                os.remove(os.path.join(w, "a.sh"))
            return out

        patch_git = mock.patch.object(worktree_base, "git", side_effect=git_then_remove_a)
        patch_git.start()
        self.addCleanup(patch_git.stop)

    def test_removed_file_skipped_other_flip_undone(self):
        fixed = worktree_repair.repair_mode_changes(self.a_dir, STAGE, TASK)
        self.assertEqual(fixed, ["b.sh"])
        self.assertEqual(git(self.d, "ls-files", "--stage", "--", "b.sh").stdout.split()[0], "100644")


class AfterDevRepairTest(unittest.TestCase):
    """A dev DONE repairs the modes before the Test lines and the review run."""

    def test_done_repairs_before_review(self):
        calls = []
        patches = [
            mock.patch.object(steps, "repair_mode_changes", side_effect=lambda *args: calls.append(args)),
            mock.patch.object(steps, "testrun_on", return_value=False),
            mock.patch.object(steps_review, "quality_or_review", return_value="next"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        a = SimpleNamespace(dir="/ws", stage=STAGE)
        out = steps._after_dev(a, {"id": TASK}, None, None, SimpleNamespace(test_ids=[], dev_done=0), {"verdict": DONE})
        self.assertEqual(out, "next")
        self.assertEqual(calls, [(os.path.abspath("/ws"), STAGE, TASK)])


if __name__ == "__main__":
    unittest.main()
