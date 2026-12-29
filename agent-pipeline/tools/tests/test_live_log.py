"""The live log tee: a run's output reaches its live log file while it runs, a child's output too, a re-exec keeps the tee, and the wave entry writes its log."""

import contextlib
import functools
import io
import json
import os
import runpy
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
from pipeline import driver_reexec, live_log
from pipeline.configuration import (
    ENV_BACKLOG_BATCH,
    ENV_FIXER_CHILD,
    ENV_RUN_NOTICE,
    FIXER_ENABLED_KEY,
    FIXER_KEY,
    FIXER_MAX_RUNS_KEY,
    LIVE_LOG_FILE,
    NO_FIXER_FLAG,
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

    def test_tee_held_open_past_the_timeout_is_killed(self):
        # a grandchild holding the tee's pipe keeps the tee alive after the scope: the wait times out, the tee is killed and logged
        with (
            unittest.mock.patch.object(live_log, "LIVE_LOG_TEE_WAIT_S", 0.2),
            self.assertLogs(live_log.logger, "ERROR") as logs,
            live_log.tee_output(self.log, fds=(self.fd,)),
        ):
            holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdout=self.fd)
            self.addCleanup(holder.wait)
            self.addCleanup(holder.kill)
        self.assertTrue(any("killed after timeout" in line for line in logs.output))
        holder.kill()
        self.assertIsNotNone(holder.wait(timeout=WAIT_S))


def _wave_child(project: str, main_body: str, release: str) -> str:
    """-> a python script that runs the real wave.py entry (its __main__ root) with pipeline.cli_wave.main replaced by a stub running MAIN_BODY, which waits for RELEASE to exist."""
    body = "".join(f"    {line}\n" for line in main_body.splitlines())
    return (
        "import os, runpy, sys, time, types, subprocess\n"
        f"sys.path.insert(0, {TOOLS_DIR!r})\n"
        "stub = types.ModuleType('pipeline.cli_wave')\n"
        "def main(**_kwargs):\n"
        f"{body}"
        f"    while not os.path.exists({release!r}):\n"
        "        time.sleep(0.05)\n"
        "    return 0\n"
        "stub.main = main\n"
        "sys.modules['pipeline.cli_wave'] = stub\n"
        f"sys.argv = [{os.path.join(TOOLS_DIR, 'wave.py')!r}, 'run', 'F', '--dir', {project!r}, {NO_FIXER_FLAG!r}]\n"
        f"runpy.run_path({os.path.join(TOOLS_DIR, 'wave.py')!r}, run_name='__main__')\n"
    )


class WaveEntryLineBufferTest(unittest.TestCase):
    def setUp(self) -> None:
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        project = tempfile.TemporaryDirectory()
        self.addCleanup(project.cleanup)
        self.run_folder = Path(project.name, ".work", "F")
        self.run_folder.mkdir(parents=True)
        self.release = os.path.join(project.name, "release")
        self.env = {k: v for k, v in os.environ.items() if k not in (ENV_RUN_NOTICE, ENV_BACKLOG_BATCH, ENV_FIXER_CHILD)}
        self.env["HOME"] = home.name
        self.project = project.name

    def start(self, main_body: str) -> subprocess.Popen[bytes]:
        proc = subprocess.Popen(
            [sys.executable, "-c", _wave_child(self.project, main_body, self.release)], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        return proc

    def log_text(self) -> str:
        path = self.run_folder / LIVE_LOG_FILE
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def test_unflushed_line_reaches_the_log_while_the_driver_runs(self):
        proc = self.start('print("driver banner")')
        self.assertTrue(_wait_for(lambda: "driver banner" in self.log_text()))
        self.assertIsNone(proc.poll())
        Path(self.release).touch()
        self.assertEqual(proc.wait(timeout=WAIT_S), 0)

    def test_banner_precedes_a_subprocess_line(self):
        proc = self.start('print("driver banner")\nsubprocess.run([sys.executable, "-c", "print(\'from subprocess\')"], check=True)')
        Path(self.release).touch()
        self.assertEqual(proc.wait(timeout=WAIT_S), 0)
        text = self.log_text()
        self.assertIn("from subprocess", text)
        self.assertLess(text.index("driver banner"), text.index("from subprocess"))


class WaveEntryLiveLogTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.project = tempfile.TemporaryDirectory()
        self.addCleanup(self.project.cleanup)
        self.run_folder = Path(self.project.name, ".work", "F")
        self.run_folder.mkdir(parents=True)
        self.wave = os.path.join(TOOLS_DIR, "wave.py")
        # fixer on with no run allowed: the driver runs as a supervised child and no fixer session can start
        Path(self.project.name, PROJECT_FILE).write_text(json.dumps({FIXER_KEY: {FIXER_ENABLED_KEY: True, FIXER_MAX_RUNS_KEY: 0}}), encoding="utf-8")

    def test_wave_run_writes_its_live_log(self):
        argv = [self.wave, "run", "F", "--dir", self.project.name]
        out = io.StringIO()
        # no re-exec may replace the test runner: the exec sink is a fake for the whole in-process run
        exec_sink = unittest.mock.Mock()
        real_reexec_now = driver_reexec.reexec_now
        # fake gh and claude first on PATH: the run never reaches them, but no real call may happen either
        fake_bin = Path(self.home.name, "fakebin")
        fake_bin.mkdir()
        for tool in ("gh", "claude"):
            Path(fake_bin, tool).write_text(f"#!/bin/sh\necho fake {tool} >&2\nexit 1\n", encoding="utf-8")
            Path(fake_bin, tool).chmod(0o755)
        with (
            unittest.mock.patch.object(sys, "argv", argv),
            unittest.mock.patch.object(sys, "path", list(sys.path)),
            unittest.mock.patch.dict(os.environ, {"HOME": self.home.name, "PATH": f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}"}),
            unittest.mock.patch.object(driver_reexec, "_execv", exec_sink),
            unittest.mock.patch.object(driver_reexec, "reexec_now", functools.partial(real_reexec_now, execute=exec_sink)),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(out),
            self.assertRaises(SystemExit),
        ):
            for var in (ENV_RUN_NOTICE, ENV_BACKLOG_BATCH, ENV_FIXER_CHILD):
                os.environ.pop(var, None)  # patch.dict restores them
            runpy.run_path(self.wave, run_name="__main__")  # the entry in process; the supervised child still runs as a program
        self.assertIn(CHILD_BLOCK_TEXT, (self.run_folder / LIVE_LOG_FILE).read_text(encoding="utf-8"))

    def test_wave_entry_runs_as_a_real_program(self):
        # one real program run of wave.py, kept so the entry itself starts as a process
        env = {k: v for k, v in os.environ.items() if k not in (ENV_RUN_NOTICE, ENV_BACKLOG_BATCH, ENV_FIXER_CHILD)}
        env["HOME"] = self.home.name
        subprocess.run([sys.executable, self.wave, "run", "F", "--dir", self.project.name], env=env, capture_output=True, check=False)
        self.assertIn(CHILD_BLOCK_TEXT, (self.run_folder / LIVE_LOG_FILE).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
