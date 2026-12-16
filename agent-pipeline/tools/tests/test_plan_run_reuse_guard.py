"""cs-plan run refuses a feature folder that already holds a job unless --reuse: plan_run_guard names the job state; cmd_run prints the refusal, writes nothing and returns EXIT_BLOCKED (temp dirs; preflight, branch checks and the run are faked)."""

import argparse
import contextlib
import io
import os
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan, plan_run_guard
from pipeline.configuration import EXIT_BLOCKED, PHASES_DIR, PLAN_FILE, REPORTS_DIR, REUSE_OPT, TASKS_FILE, WORK_DIR
from tests.support.tmpdirs import tracked_mkdtemp


class ReuseGuardFolderTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.feature = os.path.join(self.d, WORK_DIR, "f")
        os.makedirs(self.feature)

    def write(self, name, text="x"):
        with open(os.path.join(self.feature, name), "w") as f:
            f.write(text)

    def test_plan_file_is_refused_and_message_names_reuse(self):
        self.write(PLAN_FILE)
        refusal = plan_run_guard.refusal(self.feature)
        self.assertIsNotNone(refusal)
        self.assertIn(REUSE_OPT, refusal or "")

    def test_tasks_file_is_refused(self):
        self.write(TASKS_FILE)
        self.assertIsNotNone(plan_run_guard.refusal(self.feature))

    def test_phases_folder_is_refused(self):
        os.makedirs(os.path.join(self.feature, PHASES_DIR))
        self.assertIsNotNone(plan_run_guard.refusal(self.feature))

    def test_non_empty_reports_folder_is_refused(self):
        reports = os.path.join(self.feature, REPORTS_DIR)
        os.makedirs(reports)
        self.write(os.path.join(REPORTS_DIR, "a.md"))
        self.assertIsNotNone(plan_run_guard.refusal(self.feature))

    def test_empty_reports_folder_is_not_refused(self):
        os.makedirs(os.path.join(self.feature, REPORTS_DIR))
        self.assertIsNone(plan_run_guard.refusal(self.feature))

    def test_missing_folder_is_not_refused(self):
        self.assertIsNone(plan_run_guard.refusal(os.path.join(self.d, WORK_DIR, "absent")))

    def test_input_files_only_are_not_refused(self):
        self.write("feedback.md")
        self.write("prompt.md")
        self.assertIsNone(plan_run_guard.refusal(self.feature))


class ReuseGuardRunTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.pf = os.path.join(self.d, "p.md")
        with open(self.pf, "w") as f:
            f.write("goal")
        self.feature = os.path.join(self.d, WORK_DIR, "f")
        os.makedirs(os.path.join(self.feature, REPORTS_DIR))
        self.report = os.path.join(self.feature, REPORTS_DIR, "a.md")
        with open(self.report, "w") as f:
            f.write("old a")
        with open(os.path.join(self.feature, PLAN_FILE), "w") as f:
            f.write("plan")

    def cmd_run(self, reuse=False, dry_run=False):
        a = argparse.Namespace(dir=self.d, feature="f", prompt_file=self.pf, dry_run=dry_run, model="sonnet", reuse=reuse, known_red=[])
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

    def test_refused_run_returns_blocked_and_writes_nothing(self):
        before = sorted(os.listdir(self.feature))
        rc, preflight, run, printed = self.cmd_run()
        self.assertEqual(rc, EXIT_BLOCKED)
        self.assertIn(REUSE_OPT, printed)
        preflight.assert_not_called()
        run.assert_not_called()
        self.assertEqual(sorted(os.listdir(self.feature)), before)
        with open(self.report) as f:
            self.assertEqual(f.read(), "old a")

    def test_reuse_runs_as_today(self):
        rc, preflight, run, _ = self.cmd_run(reuse=True)
        self.assertEqual(rc, 2)
        preflight.assert_called_once()
        run.assert_called_once()
        self.assertFalse(os.path.exists(self.report))

    def test_dry_run_is_not_refused(self):
        rc, _, run, _ = self.cmd_run(dry_run=True)
        self.assertEqual(rc, 2)
        run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
