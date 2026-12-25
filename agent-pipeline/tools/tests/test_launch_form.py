"""Driver launch form: the plan and run commands print the launch line with its background timeout, a redirected run is not refused, the stop signal is logged before the sessions die, and the launch rule in ORCHESTRATOR.md names the same timeout."""

import contextlib
import io
import os
import signal
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pipeline import claude_proc, cli_plan, launcher_guard, plan_run_guard
from pipeline.configuration import (
    BACKGROUND_TIMEOUT_MS,
    DRIVER_CMD_NAME,
    ENV_CLAUDE_FLAGS,
    LAUNCHER_KEY,
    PERMISSION_MODE_AUTO,
    PERMISSION_MODE_FLAG,
)
from tests.support.tmpdirs import tracked_mkdtemp

PIPELINE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # holds tools/; works with no repo around it
AUTO_FLAGS = f"{PERMISSION_MODE_FLAG} {PERMISSION_MODE_AUTO}"


class LaunchLineTest(unittest.TestCase):
    def test_no_launcher_key_prints_the_driver_command_with_the_timeout(self):
        line = launcher_guard.launch_line({}, "feat")
        self.assertEqual(
            line,
            f"driver launch (run_in_background, timeout {BACKGROUND_TIMEOUT_MS} ms; no redirect, no pipe): {DRIVER_CMD_NAME} run feat",
        )

    def test_launcher_key_names_the_command(self):
        line = launcher_guard.launch_line({LAUNCHER_KEY: "python3 -I scripts/pipeline_auto.py"}, "feat")
        self.assertTrue(line.endswith(": python3 -I scripts/pipeline_auto.py run feat"), line)
        self.assertIn(f"timeout {BACKGROUND_TIMEOUT_MS} ms", line)

    def test_timeout_is_the_harness_maximum_by_default(self):
        self.assertEqual(BACKGROUND_TIMEOUT_MS, 7200000)

    def test_announce_prints_one_line(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            launcher_guard.announce({}, "feat", False)
        self.assertEqual(out.getvalue(), launcher_guard.launch_line({}, "feat") + "\n")

    def test_dry_run_prints_nothing(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            launcher_guard.announce({}, "feat", True)
        self.assertEqual(out.getvalue(), "")

    def test_repo_without_claude_safe_files_needs_no_file(self):
        # no pipeline.json, no launcher key, empty environment: the line is built from the arguments alone
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIn("run feat", launcher_guard.launch_line({}, "feat"))


class RedirectedRunTest(unittest.TestCase):
    def test_run_with_stdout_in_a_file_is_not_refused(self):
        path = os.path.join(tracked_mkdtemp(), "out.txt")
        with open(path, "w", encoding="utf-8") as f, contextlib.redirect_stdout(f):
            self.assertIsNone(launcher_guard.check({}, {}, "run", False))
        self.assertIsNone(launcher_guard.check({LAUNCHER_KEY: "x"}, {ENV_CLAUDE_FLAGS: AUTO_FLAGS}, "run", False))


class PlanRunLaunchLineTest(unittest.TestCase):
    def _args(self, dry_run):
        return types.SimpleNamespace(dry_run=dry_run, reuse=False, feature="feat", dir=tracked_mkdtemp(), session=None)

    def _run(self, rc, dry_run):
        out = io.StringIO()
        patches = [
            mock.patch.object(cli_plan, "_preflight_model"),
            mock.patch.object(cli_plan, "dirty_block", return_value=None),
            mock.patch.object(cli_plan, "red_base_block", return_value=None),
            mock.patch.object(plan_run_guard, "move_earlier_run_files"),
            mock.patch.object(cli_plan, "run", return_value=rc),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        with contextlib.redirect_stdout(out):
            cli_plan.cmd_run(self._args(dry_run))
        return out.getvalue()

    def test_successful_plan_run_prints_the_launch_line(self):
        self.assertEqual(self._run(0, False), launcher_guard.launch_line({}, "feat") + "\n")

    def test_failed_plan_run_prints_nothing(self):
        self.assertEqual(self._run(2, False), "")

    def test_dry_plan_run_prints_nothing(self):
        self.assertEqual(self._run(0, True), "")


class StopSignalLogTest(unittest.TestCase):
    def test_stop_signal_name_is_printed_before_the_sessions_are_killed(self):
        err = io.StringIO()
        seen = []

        def fake_kill_all():
            seen.append(err.getvalue())  # what was on stderr when the kill ran

        with (
            mock.patch.object(claude_proc, "kill_all", side_effect=fake_kill_all),
            contextlib.redirect_stderr(err),
            claude_proc.kill_on_signal(),
        ):
            handler = signal.getsignal(signal.SIGTERM)
            assert callable(handler)  # narrows the type for the call below
            with self.assertRaises(SystemExit):
                handler(signal.SIGTERM, None)
        self.assertEqual(len(seen), 1)
        self.assertIn("SIGTERM", seen[0])


class OrchestratorLaunchRuleTest(unittest.TestCase):
    def test_launch_rule_names_the_same_timeout(self):
        with open(os.path.join(PIPELINE_DIR, "ORCHESTRATOR.md"), encoding="utf-8") as f:
            text = f.read()
        rules = [p for p in text.split("\n\n") if p.startswith("**Driver runs in background:**")]
        self.assertEqual(len(rules), 1)
        self.assertIn(str(BACKGROUND_TIMEOUT_MS), rules[0])


if __name__ == "__main__":
    unittest.main()
