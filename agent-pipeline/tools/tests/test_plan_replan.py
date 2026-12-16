"""`cs-plan replan`: the plan files of one phase move to its backup, the note is written to the phase, the phase status stays."""

import io
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan
from pipeline import plan_files as pf
from pipeline.configuration import PHASES_DIR, PLAN_BACKUP_DIR, PLAN_FILE, PLAN_NOTES_FILE, TASKS_FILE
from pipeline.plan_replan import replan_phase
from tests.isolated import isolate_cwd
from tests.support.tmpdirs import tracked_mkdtemp

PHASE_FOLDER = "01-core"
PHASE_FILES = (TASKS_FILE, "task-1.md", "task-2.md")


class PlanReplanTest(unittest.TestCase):
    def setUp(self):
        isolate_cwd(self)
        self.d = tracked_mkdtemp()
        self.feature = os.path.join(self.d, ".work", "f")
        self.phase_dir = os.path.join(self.feature, PHASES_DIR, PHASE_FOLDER)
        self.assertEqual(self.p("plan-init", "--feature", "f", "--goal", "big goal")[0], 0)
        self.assertEqual(
            self.p("phase", "--feature", "f", "--name", "core", "--goal", "g", "--done-when", "true", "--paths", "src/core")[0],
            0,
        )
        for name in PHASE_FILES:
            with open(os.path.join(self.phase_dir, name), "w", encoding="utf-8") as f:
                f.write(f"old {name}\n")

    def p(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli_plan.main([*argv, "--dir", self.d])
        return rc, out.getvalue(), err.getvalue()

    def read_rows(self):
        with open(os.path.join(self.feature, PLAN_FILE), encoding="utf-8") as f:
            return pf.parse_phase_rows(f.read())

    def test_phase_plan_files_move_into_backup_and_note_is_written(self):
        rc, _, err = self.p("replan", "--feature", "f", "--phase", "core", "--note", "task-2 needs the core split")
        self.assertEqual(rc, 0, err)
        backup = os.path.join(self.phase_dir, PLAN_BACKUP_DIR, "01")
        self.assertEqual(sorted(os.listdir(backup)), sorted(PHASE_FILES))
        self.assertEqual(open(os.path.join(backup, "task-1.md"), encoding="utf-8").read(), "old task-1.md\n")
        for name in PHASE_FILES:
            self.assertFalse(os.path.exists(os.path.join(self.phase_dir, name)))
        self.assertEqual(open(os.path.join(self.phase_dir, PLAN_NOTES_FILE), encoding="utf-8").read(), "- task-2 needs the core split\n")

    def test_phase_status_is_unchanged(self):
        before = self.read_rows()
        self.assertEqual(self.p("replan", "--feature", "f", "--phase", "core", "--note", "again")[0], 0)
        self.assertEqual(self.read_rows(), before)

    def test_unknown_phase_raises_plan_error(self):
        with self.assertRaises(pf.PlanError):
            replan_phase(self.feature, "nope", "a note")
        for name in PHASE_FILES:
            self.assertTrue(os.path.exists(os.path.join(self.phase_dir, name)))

    def test_empty_note_is_refused_and_nothing_moves(self):
        with self.assertRaises(pf.PlanError):
            replan_phase(self.feature, "core", "   ")
        for name in PHASE_FILES:
            self.assertTrue(os.path.exists(os.path.join(self.phase_dir, name)))


if __name__ == "__main__":
    unittest.main()
