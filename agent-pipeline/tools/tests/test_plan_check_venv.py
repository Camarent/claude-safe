"""plan.py testrun: a Test line whose runner is missing (exit 127) is a setup note, not a plan error; the project's testrun_sync_cmd runs once first. A genuine failing line still counts."""

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_testrun

TASK_1 = "task-1"
TASK_2 = "task-2"
RUNNER_CMD = "scripts/dev.sh pytest -q tests/test_x.py"
SYNC_CMD = "scripts/dev.sh sync"
MISSING_RUNNER = 127
MISSING_OUTPUT = "sh: 1: scripts/dev.sh: not found"


class Judge(unittest.TestCase):
    def test_missing_runner_is_no_plan_problem(self):
        # a plan error on exit 127 would fail the plan check for a checkout that never ran sync
        self.assertEqual(plan_testrun.judge(TASK_1, RUNNER_CMD, MISSING_RUNNER, MISSING_OUTPUT), "")


class Stage(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-testrun-venv-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)
        for a in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
            subprocess.run(["git", "-C", self.root, *a], check=True, capture_output=True)
        with open(os.path.join(self.root, "f.txt"), "w") as f:
            f.write("x\n")
        for a in (["add", "f.txt"], ["commit", "-qm", "c"]):
            subprocess.run(["git", "-C", self.root, *a], check=True, capture_output=True)
        with open(os.path.join(self.d, "TASKS.md"), "w") as f:
            f.write(
                f"## Tasks\n- [ ] {TASK_1} one - owner: haiku - review: wave W1, haiku\n- [ ] {TASK_2} two - owner: haiku - review: wave W1, haiku\n\n## Graph\nwave 1: {TASK_1}, {TASK_2}\n"
            )

    def task(self, tid, test):
        with open(os.path.join(self.d, tid + ".md"), "w") as f:
            f.write(f"Type: code\nPredicted paths: f.txt\nTest: {test}\n")

    def fake(self, results, missing=False, installed_after_sync=True):
        """A runner: with MISSING, every Test line exits 127 until the sync command ran in the worktree (then it is installed, or not when INSTALLED_AFTER_SYNC is False)."""
        calls = []
        state = {"installed": False}

        def run(wt, cmd, env):
            calls.append(cmd)
            if cmd == SYNC_CMD:
                state["installed"] = installed_after_sync
                return 0, ""
            if missing and not state["installed"]:
                return MISSING_RUNNER, MISSING_OUTPUT
            return results[cmd]

        return run, calls

    def stage(self, repo_sync, runner):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            n, probs = plan_testrun.testrun_stage(self.d, self.root, runner=runner, sync_cmd=repo_sync)
        return n, probs, err.getvalue()

    def test_sync_runs_once_then_line_passes(self):
        self.task(TASK_1, RUNNER_CMD)
        self.task(TASK_2, RUNNER_CMD)
        run, calls = self.fake({RUNNER_CMD: (0, "1 passed")}, missing=True)
        n, probs, err = self.stage(SYNC_CMD, run)
        self.assertEqual(n, 2)
        self.assertEqual(probs, [])
        self.assertEqual(calls, [RUNNER_CMD, SYNC_CMD, RUNNER_CMD, RUNNER_CMD])
        self.assertEqual(calls.count(SYNC_CMD), 1)
        self.assertNotIn("setup:", err)

    def test_missing_runner_without_sync_is_setup_note(self):
        self.task(TASK_1, RUNNER_CMD)
        run, calls = self.fake({RUNNER_CMD: (0, "1 passed")}, missing=True)
        n, probs, err = self.stage(None, run)
        self.assertEqual(n, 1)
        self.assertEqual(probs, [])
        self.assertEqual(calls, [RUNNER_CMD])
        self.assertIn(f"setup: {TASK_1} Test `{RUNNER_CMD}` exit {MISSING_RUNNER}", err)

    def test_still_missing_after_sync_is_setup_note_not_problem(self):
        self.task(TASK_1, RUNNER_CMD)
        run, calls = self.fake({RUNNER_CMD: (0, "1 passed")}, missing=True, installed_after_sync=False)
        _, probs, err = self.stage(SYNC_CMD, run)
        self.assertEqual(probs, [])
        self.assertEqual(calls, [RUNNER_CMD, SYNC_CMD, RUNNER_CMD])
        self.assertIn("setup:", err)

    def test_genuine_failing_line_is_not_setup(self):
        # decoy: exit 1 with a missing-runner text is a failing line, not a setup note; it still counts as a problem
        self.task(TASK_1, RUNNER_CMD)
        run, calls = self.fake({RUNNER_CMD: (1, "sh: 1: pytestx: command not found")})
        _, probs, err = self.stage(SYNC_CMD, run)
        self.assertEqual(len(probs), 1)
        self.assertIn(TASK_1, probs[0])
        self.assertNotIn("setup:", err)
        self.assertNotIn(SYNC_CMD, calls)

    def test_assertion_failure_is_accepted_without_sync(self):
        self.task(TASK_1, RUNNER_CMD)
        run, calls = self.fake({RUNNER_CMD: (1, "AssertionError: 2 != 3")})
        _, probs, err = self.stage(SYNC_CMD, run)
        self.assertEqual(probs, [])
        self.assertEqual(calls, [RUNNER_CMD])
        self.assertNotIn("setup:", err)


if __name__ == "__main__":
    unittest.main()
