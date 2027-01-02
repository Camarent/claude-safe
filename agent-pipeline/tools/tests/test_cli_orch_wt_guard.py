"""orch retry|skip refuse from inside a job worktree dir and name the main checkout; other cwds and subcommands run as before."""

import os
import shutil
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_orch
from pipeline.configuration import CLEANUP_WT_DIR
from tests.support.tmpdirs import tracked_mkdtemp


class OrchJobWorktreeGuardTest(unittest.TestCase):
    def setUp(self):
        self.main_checkout = os.path.realpath(tracked_mkdtemp())
        self.addCleanup(shutil.rmtree, self.main_checkout, ignore_errors=True)
        old = os.getcwd()
        self.addCleanup(os.chdir, old)

    def enter(self, *parts):
        path = os.path.join(self.main_checkout, *parts)
        os.makedirs(path, exist_ok=True)
        os.chdir(path)
        return path

    def test_retry_from_a_job_worktree_dir_is_refused_and_names_the_main_checkout(self):
        self.enter(CLEANUP_WT_DIR, "stage", "task-6")
        with self.assertRaises(SystemExit) as cm:
            cli_orch.main(["retry", "--stage", "s", "--step", "task-1"])
        message = str(cm.exception.code)
        self.assertEqual(message.count("\n"), 0)
        self.assertIn(f"--dir {self.main_checkout}", message)

    def test_skip_from_a_job_worktree_dir_is_refused(self):
        self.enter(CLEANUP_WT_DIR, "stage", "task-6")
        with self.assertRaises(SystemExit) as cm:
            cli_orch.main(["skip", "--stage", "s", "--step", "task-1"])
        self.assertIn(f"--dir {self.main_checkout}", str(cm.exception.code))

    def test_dir_decides_and_not_the_current_folder(self):
        path = self.enter(CLEANUP_WT_DIR, "stage", "task-6")
        with self.assertRaises(SystemExit) as cm:
            cli_orch.main(["retry", "--dir", self.main_checkout, "--stage", "s", "--step", "task-1"])
        self.assertNotIn("job worktree", str(cm.exception.code))
        os.chdir(self.main_checkout)
        with self.assertRaises(SystemExit) as cm:
            cli_orch.main(["retry", "--dir", path, "--stage", "s", "--step", "task-1"])
        self.assertIn("is a job worktree", str(cm.exception.code))

    def test_a_decoy_dir_named_wt_without_the_dot_is_not_refused(self):
        path = self.enter("wt", "stage", "task-6")
        self.assertIsNone(cli_orch._refuse_in_job_worktree(path, "retry"))

    def test_a_main_checkout_that_lives_under_a_wt_dir_is_not_refused(self):
        path = self.enter("data", CLEANUP_WT_DIR, "repo")
        self.assertIsNone(cli_orch._refuse_in_job_worktree(path, "retry"))

    def test_other_subcommands_are_not_refused_inside_a_job_worktree_dir(self):
        path = self.enter(CLEANUP_WT_DIR, "stage", "task-6")
        self.assertIsNone(cli_orch._refuse_in_job_worktree(path, "next"))
        self.assertIsNone(cli_orch._refuse_in_job_worktree(path, "report"))

    def test_retry_outside_a_job_worktree_dir_is_not_refused(self):
        path = self.enter("course")
        self.assertIsNone(cli_orch._refuse_in_job_worktree(path, "retry"))
        self.assertIsNone(cli_orch._refuse_in_job_worktree(path, "skip"))


if __name__ == "__main__":
    unittest.main()
