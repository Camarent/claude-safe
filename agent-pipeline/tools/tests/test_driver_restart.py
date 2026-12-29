"""Restart of a crashed driver: supervise relaunches a driver that died by a signal or with an unnamed exit code, within the max_restarts limit kept in the block folder; a forwarded signal is never restarted. Every process is a fake."""

import contextlib
import io
import os
import signal
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import fixer_launch, fixer_metrics
from pipeline.configuration import BLOCKED_FILE, EV_RETRY, EXIT_LIMIT, EXIT_OK, ORCH_LOG, WORK_DIR
from pipeline.fixer_hook import FixerSettings, SuperviseHooks, supervise
from pipeline.util import append_jsonl

SIGKILL_CODE = -signal.SIGKILL  # a Popen code of a driver killed by a signal: negative, the signal number
SIGTERM_CODE = -signal.SIGTERM
UNNAMED_CODE = 1  # an uncaught error: exit 1 is not a code EXIT_CODES names


def _no_asks(folder):
    return []


class ScriptedDriver:
    """Driver stub: returns the scripted codes in order and counts the starts."""

    def __init__(self, codes):
        self.codes = list(codes)
        self.starts = 0

    def __call__(self):
        self.starts += 1
        return self.codes.pop(0)


class SupervisePaths(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stage = os.path.join(tmp.name, "stage-x")
        os.makedirs(self.stage)

    def _supervise(self, codes, max_restarts=2, stopped=lambda: False, enabled=True):
        driver = ScriptedDriver(codes)

        def no_fixer(stage, asks, reports, brief=""):
            raise AssertionError("no fixer session may run on a crash")

        def record(*args):
            raise AssertionError("no fixer run may be recorded on a crash")

        settings = FixerSettings(enabled=enabled, max_runs=2, max_restarts=max_restarts)
        with contextlib.redirect_stderr(io.StringIO()):
            code = supervise(self.stage, self.stage, driver, no_fixer, _no_asks, settings, record, SuperviseHooks(stopped=stopped))
        return code, driver.starts

    def test_signal_death_is_relaunched(self):
        code, starts = self._supervise([SIGKILL_CODE, EXIT_OK])
        self.assertEqual((code, starts), (EXIT_OK, 2))

    def test_unnamed_exit_code_is_relaunched(self):
        code, starts = self._supervise([UNNAMED_CODE, EXIT_OK])
        self.assertEqual((code, starts), (EXIT_OK, 2))

    def test_documented_exit_code_is_not_relaunched(self):
        for documented in (EXIT_OK, EXIT_LIMIT):
            with self.subTest(code=documented):
                code, starts = self._supervise([documented])
                self.assertEqual((code, starts), (documented, 1))

    def test_disabled_fixer_crash_is_not_relaunched(self):
        # --no-fixer: the driver exits as before, a crash is not relaunched
        code, starts = self._supervise([SIGKILL_CODE, EXIT_OK], enabled=False)
        self.assertEqual((code, starts), (SIGKILL_CODE, 1))

    def test_forwarded_signal_is_not_relaunched(self):
        code, starts = self._supervise([SIGTERM_CODE], stopped=lambda: True)
        self.assertEqual((code, starts), (SIGTERM_CODE, 1))

    def test_restart_row_is_stored_in_block_folder(self):
        code, starts = self._supervise([SIGKILL_CODE, SIGKILL_CODE, EXIT_OK])
        self.assertEqual((code, starts), (EXIT_OK, 3))
        self.assertEqual([row["code"] for row in fixer_metrics.read_restarts(self.stage)], [SIGKILL_CODE, SIGKILL_CODE])

    def test_second_supervise_call_counts_stored_rows(self):
        self.assertEqual(self._supervise([SIGKILL_CODE, SIGKILL_CODE], max_restarts=1), (SIGKILL_CODE, 2))
        # a relaunch of the stage: the one stored restart already uses the limit, so the driver is not started again
        self.assertEqual(self._supervise([SIGKILL_CODE, EXIT_OK], max_restarts=1), (SIGKILL_CODE, 1))

    def test_lead_retry_resets_restart_count(self):
        self.assertEqual(self._supervise([SIGKILL_CODE, SIGKILL_CODE], max_restarts=1), (SIGKILL_CODE, 2))
        newest = fixer_metrics.read_restarts(self.stage)[-1]["t"]
        append_jsonl(os.path.join(self.stage, ORCH_LOG), {"ev": EV_RETRY, "task": "a1", "t": newest + 1, "note": "lead retry"})
        self.assertEqual(self._supervise([SIGKILL_CODE, EXIT_OK], max_restarts=1), (EXIT_OK, 2))

    def test_limit_stops_with_last_code_and_writes_blocked(self):
        code, starts = self._supervise([SIGKILL_CODE, UNNAMED_CODE], max_restarts=1)
        self.assertEqual((code, starts), (UNNAMED_CODE, 2))
        with open(os.path.join(self.stage, BLOCKED_FILE), encoding="utf-8") as fh:
            self.assertIn("exit code 1", fh.read())

    def test_limit_keeps_existing_blocked_md(self):
        with open(os.path.join(self.stage, BLOCKED_FILE), "w", encoding="utf-8") as fh:
            fh.write("driver text\n")
        self.assertEqual(self._supervise([SIGKILL_CODE, SIGKILL_CODE], max_restarts=1), (SIGKILL_CODE, 2))
        with open(os.path.join(self.stage, BLOCKED_FILE), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "driver text\n")


class LaunchForwardedSignal(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = tmp.name
        self.stage = os.path.join(self.repo, WORK_DIR, "F")
        os.makedirs(self.stage)

    def test_sigterm_forwarded_to_child_is_not_relaunched(self):
        spawned = []

        class ChildSentSigterm:
            """A child fake: the parent's SIGTERM handler runs as the child stops (called directly, no real signal), then the child exits by it."""

            def wait(self):
                handler = signal.getsignal(signal.SIGTERM)
                assert callable(handler), handler
                handler(signal.SIGTERM, None)
                return SIGTERM_CODE

            def send_signal(self, signum):
                pass

        def spawn(cmd, **kw):
            spawned.append(cmd)
            return ChildSentSigterm()

        def no_session(stage, asks, reports):
            raise AssertionError("no fixer session may run on a forwarded stop")

        code = fixer_launch.launch(["run", "F", "--dir", self.repo], os.path.join(self.repo, "child.py"), {}, spawn=spawn, make_fixer=lambda cwd: no_session)
        self.assertEqual((code, len(spawned)), (SIGTERM_CODE, 1))


if __name__ == "__main__":
    unittest.main()
