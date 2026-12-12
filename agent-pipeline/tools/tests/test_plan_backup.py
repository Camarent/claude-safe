"""Plan backup: a plan-init that finds root plan files moves them into a new numbered backup folder; nothing else moves."""

import io
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan
from pipeline.configuration import GAPS_FILE, PLAN_BACKUP_DIR, PLAN_FILE, PLAN_REVIEW_REPORT_FILE, TASKS_FILE
from pipeline.plan_backup import backup_root_plan
from tests.isolated import isolate_cwd
from tests.support.tmpdirs import tracked_mkdtemp

ROOT_FILES = (TASKS_FILE, "task-1.md", "task-2.md", GAPS_FILE, PLAN_REVIEW_REPORT_FILE)


class PlanBackupTest(unittest.TestCase):
    def setUp(self):
        isolate_cwd(self)
        self.d = tracked_mkdtemp()
        self.feature = os.path.join(self.d, ".work", "f")
        self.assertEqual(self.p("plan-init", "--feature", "f", "--goal", "big goal")[0], 0)
        self.assertEqual(
            self.p("phase", "--feature", "f", "--name", "core", "--goal", "g", "--done-when", "true", "--paths", "src/core")[0],
            0,
        )
        self.write_root_files()

    def p(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli_plan.main([*argv, "--dir", self.d])
        return rc, out.getvalue(), err.getvalue()

    def write_root_files(self):
        for name in ROOT_FILES:
            with open(os.path.join(self.feature, name), "w", encoding="utf-8") as f:
                f.write(f"old {name}\n")

    def backup_dir(self):
        return os.path.join(self.feature, PLAN_BACKUP_DIR)

    def test_root_plan_files_move_into_one_backup_folder(self):
        self.assertEqual(self.p("plan-init", "--feature", "f", "--goal", "again")[0], 0)
        folder = os.path.join(self.backup_dir(), "01")
        self.assertEqual(sorted(os.listdir(folder)), sorted(ROOT_FILES))
        self.assertEqual(open(os.path.join(folder, "task-1.md"), encoding="utf-8").read(), "old task-1.md\n")
        for name in ROOT_FILES:
            self.assertFalse(os.path.exists(os.path.join(self.feature, name)))

    def test_plan_md_and_phases_folder_are_not_moved(self):
        plan = os.path.join(self.feature, PLAN_FILE)
        before = open(plan, encoding="utf-8").read()
        folder = backup_root_plan(self.feature)
        if folder is None:
            self.fail("backup_root_plan moved nothing")
        self.assertEqual(open(plan, encoding="utf-8").read(), before)
        self.assertTrue(os.path.isdir(os.path.join(self.feature, "phases", "01-core")))
        self.assertFalse(os.path.exists(os.path.join(folder, PLAN_FILE)))

    def test_feature_without_root_files_is_a_no_op(self):
        for name in ROOT_FILES:
            os.remove(os.path.join(self.feature, name))
        self.assertIsNone(backup_root_plan(self.feature))
        self.assertFalse(os.path.exists(self.backup_dir()))

    def test_second_plan_init_keeps_the_first_backup(self):
        self.assertEqual(self.p("plan-init", "--feature", "f", "--goal", "again")[0], 0)
        self.write_root_files()
        self.assertEqual(self.p("plan-init", "--feature", "f", "--goal", "third")[0], 0)
        self.assertEqual(sorted(os.listdir(self.backup_dir())), ["01", "02"])
        self.assertEqual(open(os.path.join(self.backup_dir(), "01", TASKS_FILE), encoding="utf-8").read(), f"old {TASKS_FILE}\n")
        self.assertEqual(open(os.path.join(self.backup_dir(), "02", TASKS_FILE), encoding="utf-8").read(), f"old {TASKS_FILE}\n")
