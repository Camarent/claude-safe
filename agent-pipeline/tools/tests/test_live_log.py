"""The live log tee: a run's output reaches its live log file while it runs, a child's output too, a re-exec keeps the tee, and the wave entry writes its log."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
from collections.abc import Callable
from pathlib import Path

TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS_DIR)
from pipeline import live_log
from pipeline.configuration import (
    ENV_BACKLOG_BATCH,
    ENV_FIXER_CHILD,
    ENV_RUN_NOTICE,
    FIXER_ENABLED_KEY,
    FIXER_KEY,
    FIXER_MAX_RUNS_KEY,
    LIVE_LOG_FILE,
    PROJECT_FILE,
)

WAIT_S = 10.0  # the longest a test waits for the tee to copy a line
POLL_S = 0.05  # the pause between two looks at the log file while a test waits
CHILD_BLOCK_TEXT = "no plan: run plan.py run first"  # printed by the supervised child driver of an empty run folder


def _wait_for(predicate: Callable[[], bool]) -> bool:
    """-> True once PREDICATE holds, False when it still does not hold after WAIT_S."""
    deadline = time.monotonic() + WAIT_S
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(POLL_S)
    return predicate()


class TeeOutputTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = os.path.join(tmp.name, "driver.log")
        out = tempfile.TemporaryFile()
        self.addCleanup(out.close)
        self.fd = out.fileno()

    def read_log(self) -> str:
        with open(self.log, encoding="utf-8") as handle:
            return handle.read()

    def test_line_is_readable_before_exit(self):
        Path(self.log).touch()
        with live_log.tee_output(self.log, fds=(self.fd,)):
            os.write(self.fd, b"first line\n")
            self.assertTrue(_wait_for(lambda: "first line" in self.read_log()))

    def test_child_process_output_is_copied(self):
        with live_log.tee_output(self.log, fds=(self.fd,)):
            subprocess.run([sys.executable, "-c", "print('from child')"], stdout=self.fd, check=True)
        self.assertIn("from child", self.read_log())

    def test_tee_survives_exec_of_a_new_python(self):
        script = (
            "import os, sys\n"
            f"sys.path.insert(0, {TOOLS_DIR!r})\n"
            "from pipeline import live_log\n"
            f"with live_log.tee_output({self.log!r}):\n"
            "    os.execv(sys.executable, [sys.executable, '-c', \"print('after exec', flush=True)\"])\n"
        )
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=True)
        self.assertIn("after exec", result.stdout)
        self.assertTrue(_wait_for(lambda: "after exec" in self.read_log()))

    def test_unstartable_tee_keeps_the_fd(self):
        payload = b"still written\n"
        with unittest.mock.patch.object(live_log, "LIVE_LOG_TEE", ("no-such-tee-binary-xyz",)), live_log.tee_output(self.log, fds=(self.fd,)):
            os.write(self.fd, payload)
        os.lseek(self.fd, 0, os.SEEK_SET)
        self.assertEqual(os.read(self.fd, len(payload)), payload)
        self.assertFalse(os.path.exists(self.log))

    def test_pipe_failure_keeps_the_fd(self):
        payload = b"written without a tee\n"
        with unittest.mock.patch.object(live_log.os, "pipe", side_effect=OSError(24, "Too many open files")), live_log.tee_output(self.log, fds=(self.fd,)):
            os.write(self.fd, payload)
        os.lseek(self.fd, 0, os.SEEK_SET)
        self.assertEqual(os.read(self.fd, len(payload)), payload)
        self.assertFalse(os.path.exists(self.log))

    def test_closed_stdout_at_exit_is_logged_not_raised(self):
        closed = unittest.mock.Mock()
        closed.flush.side_effect = BrokenPipeError(32, "Broken pipe")
        with (
            unittest.mock.patch.object(sys, "stdout", closed),
            self.assertLogs(live_log.logger, "ERROR") as logs,
            live_log.tee_output(self.log, fds=(self.fd,)),
        ):
            os.write(self.fd, b"at exit\n")
        self.assertIn("BrokenPipeError", logs.output[0])


class WaveEntryLiveLogTest(unittest.TestCase):
    def test_wave_run_writes_its_live_log(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        project = tempfile.TemporaryDirectory()
        self.addCleanup(project.cleanup)
        run_folder = Path(project.name, ".work", "F")
        run_folder.mkdir(parents=True)
        wave = os.path.join(TOOLS_DIR, "wave.py")
        # fixer on with no run allowed: the driver runs as a supervised child and no fixer session can start
        Path(project.name, PROJECT_FILE).write_text(json.dumps({FIXER_KEY: {FIXER_ENABLED_KEY: True, FIXER_MAX_RUNS_KEY: 0}}), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k not in (ENV_RUN_NOTICE, ENV_BACKLOG_BATCH, ENV_FIXER_CHILD)}
        env["HOME"] = home.name
        subprocess.run([sys.executable, wave, "run", "F", "--dir", project.name], env=env, capture_output=True, check=False)
        self.assertIn(CHILD_BLOCK_TEXT, (run_folder / LIVE_LOG_FILE).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
