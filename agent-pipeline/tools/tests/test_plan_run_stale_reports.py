"""cs-plan run moves the reports of an earlier run of the same feature name into old-run (temp dir; the model, git and run steps are faked)."""

import argparse
import os
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan
from pipeline.configuration import OLD_RUN_DIR, PHASES_DIR, REPORTS_DIR, WORK_DIR
from tests.support.tmpdirs import tracked_mkdtemp


class StaleReportsTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.pf = os.path.join(self.d, "p")
        with open(self.pf, "w") as f:
            f.write("goal")
        self.feature = os.path.join(self.d, WORK_DIR, "f")
        self.reports = os.path.join(self.feature, REPORTS_DIR)
        os.makedirs(self.reports)
        self.write(os.path.join(self.reports, "a.md"), "old a")
        self.write(os.path.join(self.reports, "b.md"), "old b")
        self.old = os.path.join(self.feature, OLD_RUN_DIR)

    def write(self, path, text):
        with open(path, "w") as f:
            f.write(text)

    def cmd_run(self, dry_run=False):
        a = argparse.Namespace(dir=self.d, feature="f", prompt_file=self.pf, dry_run=dry_run, model="sonnet", reuse=True)
        with (
            mock.patch.object(cli_plan, "_preflight_model"),
            mock.patch.object(cli_plan, "dirty_block", return_value=None),
            mock.patch.object(cli_plan, "red_base_block", return_value=None),
            mock.patch.object(cli_plan, "run", return_value=0),
        ):
            return cli_plan.cmd_run(a)

    def test_stale_reports_move_to_old_run(self):
        self.cmd_run()
        self.assertEqual(sorted(os.listdir(os.path.join(self.old, REPORTS_DIR))), ["a.md", "b.md"])
        self.assertEqual(os.listdir(self.reports), [])

    def test_second_run_is_noop(self):
        self.cmd_run()
        self.cmd_run()
        self.assertEqual(sorted(os.listdir(os.path.join(self.old, REPORTS_DIR))), ["a.md", "b.md"])
        self.assertFalse(os.path.exists(os.path.join(self.feature, OLD_RUN_DIR + "-2")))

    def test_existing_old_run_is_kept_and_new_one_numbered(self):
        kept = os.path.join(self.old, REPORTS_DIR)
        os.makedirs(kept)
        self.write(os.path.join(kept, "keep.md"), "earlier")
        self.cmd_run()
        self.assertEqual(os.listdir(kept), ["keep.md"])
        numbered = os.path.join(self.feature, OLD_RUN_DIR + "-2", REPORTS_DIR)
        self.assertEqual(sorted(os.listdir(numbered)), ["a.md", "b.md"])

    def test_dry_run_leaves_reports_untouched(self):
        self.cmd_run(dry_run=True)
        self.assertEqual(sorted(os.listdir(self.reports)), ["a.md", "b.md"])
        self.assertFalse(os.path.exists(self.old))

    def test_missing_reports_dir_creates_nothing(self):
        shutil.rmtree(self.reports)
        self.cmd_run()
        self.assertFalse(os.path.exists(self.old))

    def test_blocked_run_leaves_reports_in_place(self):
        with (
            mock.patch.object(cli_plan, "_preflight_model"),
            mock.patch.object(cli_plan, "dirty_block", return_value="tree is dirty"),
            mock.patch.object(cli_plan, "red_base_block", return_value=None),
            mock.patch.object(cli_plan, "run", return_value=0) as run_mock,
            mock.patch.object(cli_plan, "_blocked", return_value=3) as blocked_mock,
        ):
            a = argparse.Namespace(dir=self.d, feature="f", prompt_file=self.pf, dry_run=False, model="sonnet", reuse=True)
            self.assertEqual(cli_plan.cmd_run(a), 3)
        blocked_mock.assert_called_once()
        run_mock.assert_not_called()
        self.assertEqual(sorted(os.listdir(self.reports)), ["a.md", "b.md"])
        self.assertFalse(os.path.exists(self.old))

    def test_phases_dir_is_not_touched(self):
        phases = os.path.join(self.feature, PHASES_DIR)
        os.makedirs(phases)
        self.write(os.path.join(phases, "p.md"), "phase")
        self.cmd_run()
        self.assertEqual(os.listdir(phases), ["p.md"])


if __name__ == "__main__":
    unittest.main()
