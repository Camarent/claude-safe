"""cs-plan run holds the repo's plan run lock: a second run on the same repo is refused naming the running feature and pid; a dry run takes no lock (temp dirs; preflight, branch checks and the run are faked)."""

import argparse
import contextlib
import io
import os
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan, plan_run_lock
from pipeline.configuration import EXIT_BLOCKED, PLAN_RUN_LOCK, WORK_DIR
from tests.support.tmpdirs import tracked_mkdtemp


class PlanRunLockTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)

    def test_second_holder_is_refused_naming_feature_and_pid(self):
        self.assertIsNone(plan_run_lock.take(self.repo, "first-feature"))
        self.addCleanup(plan_run_lock.release, self.repo)
        refusal = plan_run_lock.take(self.repo, "second-feature")
        self.assertIsNotNone(refusal)
        self.assertIn("first-feature", refusal or "")
        self.assertIn(f"pid {os.getpid()}", refusal or "")

    def test_lock_is_free_again_after_release(self):
        self.assertIsNone(plan_run_lock.take(self.repo, "first-feature"))
        plan_run_lock.release(self.repo)
        self.assertIsNone(plan_run_lock.take(self.repo, "second-feature"))
        self.addCleanup(plan_run_lock.release, self.repo)

    def test_lock_file_sits_in_work_dir(self):
        self.assertEqual(plan_run_lock.lock_path(self.repo), os.path.join(self.repo, WORK_DIR, PLAN_RUN_LOCK))


class PlanRunLockCmdRunTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.pf = os.path.join(self.d, "p.md")
        with open(self.pf, "w") as f:
            f.write("goal")

    def cmd_run(self, feature="f", dry_run=False):
        a = argparse.Namespace(dir=self.d, feature=feature, prompt_file=self.pf, dry_run=dry_run, model="sonnet", reuse=False, known_red=[])
        out = io.StringIO()
        with (
            mock.patch.object(cli_plan, "_preflight_model") as preflight,
            mock.patch.object(cli_plan, "dirty_block", return_value=None),
            mock.patch.object(cli_plan, "red_base_block", return_value=None),
            mock.patch.object(cli_plan, "run", return_value=2) as run,
            contextlib.redirect_stdout(out),
        ):
            rc = cli_plan.cmd_run(a)
        return rc, preflight, run, out.getvalue()

    def test_run_refused_while_another_run_holds_the_lock(self):
        self.assertIsNone(plan_run_lock.take(self.d, "other-feature"))
        self.addCleanup(plan_run_lock.release, self.d)
        rc, preflight, run, printed = self.cmd_run()
        self.assertEqual(rc, EXIT_BLOCKED)
        self.assertIn("other-feature", printed)
        preflight.assert_not_called()
        run.assert_not_called()

    def test_run_takes_and_releases_the_lock(self):
        rc, _, run, _ = self.cmd_run()
        self.assertEqual(rc, 2)
        run.assert_called_once()
        self.assertIsNone(plan_run_lock.take(self.d, "next-feature"))
        self.addCleanup(plan_run_lock.release, self.d)

    def test_dry_run_takes_no_lock(self):
        self.assertIsNone(plan_run_lock.take(self.d, "other-feature"))
        self.addCleanup(plan_run_lock.release, self.d)
        rc, _, run, _ = self.cmd_run(dry_run=True)
        self.assertEqual(rc, 2)
        run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
