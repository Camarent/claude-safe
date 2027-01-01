"""cs-plan task prints the stage-check errors that the added task introduces, on stderr; a stage not yet started prints nothing extra."""

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import cli_plan, plan_collect
from pipeline.configuration import E2E_PREFIX
from tests.support.tmpdirs import tracked_mkdtemp

E2E_TASK = "task-1"
UI_TASK = "task-2"
TASKS_MD = (
    "UI: yes\n## Tasks\n"
    f"- [ ] {E2E_TASK} stage - owner: haiku - review: task\n"
    f"- [ ] {UI_TASK} stage - owner: haiku - review: task\n"
    "\n## Graph\nGraph: depends\n"
)
E2E_TEXT = (
    "# task-1: the flow\nPredicted paths: tests/e2e/test_flow.py\nPattern: tests/e2e/test_flow.py:1\nturns <= 10\n"
    "Test: cs-qrun -- pytest tests/e2e/test_flow.py\nDone: the end-to-end flow passes against a real server\n"
)
UI_TEXT = (
    "# task-2: the page\nUI: yes\nPredicted paths: src/ui.py\nPattern: src/ui.py:1\nturns <= 10\n"
    "Test: cs-qrun -- pytest tests/test_ui.py\nDone: the page renders\n"
)
REPO_FILES = ("tests/e2e/test_flow.py", "tests/test_ui.py")
PLAIN_TEST = "cs-qrun -- pytest tests/test_ui.py"
BAD_TEST = "python3 -I x"  # a Test line a dev session may not run: the stage check flags it as a new error


class StageChecksOnTaskTest(unittest.TestCase):
    """A ui stage: the stage check is green with its end-to-end task and red once that task is replaced by a plain one."""

    maxDiff = None

    def setUp(self):
        self.root = tracked_mkdtemp()
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)
        for rel in REPO_FILES:
            Path(self.root, rel).parent.mkdir(parents=True, exist_ok=True)
            Path(self.root, rel).write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
        Path(self.d, "TASKS.md").write_text(TASKS_MD, encoding="utf-8")
        Path(self.d, E2E_TASK + ".md").write_text(E2E_TEXT, encoding="utf-8")
        Path(self.d, UI_TASK + ".md").write_text(UI_TEXT, encoding="utf-8")
        self.base = argparse.Namespace(stage="s", dir=self.root)
        collected = mock.patch.object(plan_collect, "_collect_code", return_value=0)  # the collect run has its own tests, and one takes a second
        collected.start()
        self.addCleanup(collected.stop)

    def start(self, task=UI_TASK):
        """Record a dispatch of TASK, so the stage counts as started."""
        Path(self.d, "orch.jsonl").write_text(json.dumps({"ev": "dispatch", "task": task}) + "\n", encoding="utf-8")

    def add(self, task_id, test, before=None):
        """Run cmd_task for TASK_ID (or insert before task N) with Test line TEST -> (rc, stderr lines)."""
        if before:
            args = cli_plan.build().parse_args(
                [
                    "task",
                    "--stage=s",
                    f"--dir={self.root}",
                    f"--before={before}",
                    "--title=plain",
                    "--paths=src/plain.py",
                    f"--test={test}",
                    "--done=the check passes",
                ]
            )
        else:
            args = cli_plan._batch_args(self.base, 1, {"id": task_id, "title": "plain", "paths": "src/plain.py", "test": test, "done": "the check passes"})
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = cli_plan.cmd_task(args)
        return rc, err.getvalue().splitlines()

    def test_green_before_and_e2e_error_after_on_stderr(self):
        self.start()
        self.assertEqual(cli_plan._stage_errors(self.d), [])
        rc, lines = self.add(1, PLAIN_TEST)
        self.assertEqual(rc, 0)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith(E2E_PREFIX))
        self.assertEqual(cli_plan._stage_errors(self.d), lines)

    def test_errors_that_existed_before_are_not_repeated(self):
        self.start()
        self.add(1, PLAIN_TEST)  # the e2e error is now there before the next add
        rc, lines = self.add(3, BAD_TEST)
        self.assertEqual(rc, 0)
        self.assertEqual(len(lines), 1)
        self.assertNotIn(E2E_PREFIX, lines[0])
        self.assertIn("task-3", lines[0])
        self.assertTrue(Path(self.d, "task-3.md").exists())

    def test_renumbered_old_error_is_not_repeated(self):
        """task-1 started, task-2 has a bad Test line from before: `task --before 2` renumbers task-2 to task-3; its error is old, not new."""
        self.start(E2E_TASK)
        Path(self.d, "TASKS.md").write_text("Graph: depends\n" + TASKS_MD, encoding="utf-8")  # the new form renumbers
        Path(self.d, UI_TASK + ".md").write_text(UI_TEXT.replace(PLAIN_TEST, BAD_TEST) + "Inputs: src/plain.py\n", encoding="utf-8")
        old = cli_plan._stage_errors(self.d)
        self.assertTrue(any(UI_TASK in x for x in old))
        rc, lines = self.add(None, PLAIN_TEST, before=2)
        self.assertEqual(rc, 2)  # the insert's own exit code: the old bad Test line is still in the result
        self.assertIn(BAD_TEST, Path(self.d, "task-3.md").read_text(encoding="utf-8"))  # renumbered: old task-2 is task-3
        self.assertEqual(lines, [])

    def test_stage_not_started_prints_nothing_extra(self):
        rc, lines = self.add(1, PLAIN_TEST)
        self.assertEqual(rc, 0)
        self.assertEqual(lines, [])
        self.assertTrue(cli_plan._stage_errors(self.d))

    def test_before_path_reports_the_new_error(self):
        self.start()
        rc, lines = self.add(None, BAD_TEST, before=1)
        self.assertEqual(rc, 2)  # the insert's own exit code: 2 when the result has errors, unchanged by the notice
        self.assertTrue(any(BAD_TEST in x for x in lines))
        self.assertEqual(lines, cli_plan._stage_errors(self.d))
