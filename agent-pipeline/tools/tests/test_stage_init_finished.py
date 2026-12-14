"""stage-init on a stage folder that holds a finished stage: refused by name, or moved aside with --archive."""

import io
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan

FINISHED_ORCH = (
    '{"ev": "dispatch", "task": "cleanup", "id": "a1", "agent": "script", "role": "script"}\n'
    '{"ev": "report", "task": "cleanup", "id": "a1", "role": "script", "verdict": "DONE", "t": 9999999999}\n'
)
OLD_TASKS = "# Stage: s\nGoal: old\nflags: \n\n## Tasks\n\n- task-1 old work - dev: wave W1\n"


class StageInitFinishedTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-project-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.work = Path(self.root, ".work")
        self.stage = self.work / "s"

    def init(self, *extra):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli_plan.main(["stage-init", "--stage", "s", "--goal", "new goal", *extra, "--dir", self.root])
        return rc, out.getvalue(), err.getvalue()

    def make_finished_stage(self):
        self.stage.mkdir(parents=True)
        (self.stage / "TASKS.md").write_text(OLD_TASKS, encoding="utf-8")
        (self.stage / "orch.jsonl").write_text(FINISHED_ORCH, encoding="utf-8")

    def test_finished_stage_name_is_refused_and_folder_kept(self):
        self.make_finished_stage()
        rc, _, err = self.init()
        self.assertEqual(rc, 2)
        self.assertIn(str(self.stage), err)
        self.assertIn("--archive", err)
        self.assertEqual((self.stage / "TASKS.md").read_text(encoding="utf-8"), OLD_TASKS)

    def test_archive_moves_finished_folder_aside_and_new_plan_is_clean(self):
        self.make_finished_stage()
        rc, out, _ = self.init("--archive")
        self.assertEqual(rc, 0)
        archived = [p for p in self.work.iterdir() if p.name.startswith("s-")]
        self.assertEqual(len(archived), 1)
        self.assertEqual((archived[0] / "TASKS.md").read_text(encoding="utf-8"), OLD_TASKS)
        new_tasks = (self.stage / "TASKS.md").read_text(encoding="utf-8")
        self.assertIn("Goal: new goal", new_tasks)
        self.assertNotIn("task-1", new_tasks)
        self.assertFalse(os.path.exists(self.stage / "orch.jsonl"))
        self.assertIn(str(archived[0]), out)

    def test_empty_folder_still_initialises(self):
        self.stage.mkdir(parents=True)
        rc, _, _ = self.init()
        self.assertEqual(rc, 0)
        self.assertIn("Goal: new goal", (self.stage / "TASKS.md").read_text(encoding="utf-8"))

    def test_unfinished_stage_with_tasks_but_no_cleanup_is_not_refused(self):
        self.stage.mkdir(parents=True)
        (self.stage / "TASKS.md").write_text(OLD_TASKS, encoding="utf-8")
        rc, _, _ = self.init()
        self.assertEqual(rc, 0)
        self.assertIn("Goal: new goal", (self.stage / "TASKS.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
