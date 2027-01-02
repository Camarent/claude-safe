"""timed_run: nothing a command starts stays, whatever ends the command or the process that runs it; and the throwaway checkout that a kill leaves behind."""

import contextlib
import os
import select
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS))
from pipeline import cleanup, plan_testrun, timed_run, worktree_setup
from pipeline.configuration import PLAN_TESTRUN_TMP_PREFIX
from pipeline.scratch import pid_alive
from tests.support.tmpdirs import tracked_mkdtemp

HANG_S = 120.0  # only ends a test that hangs: every wait below ends at its event
BACKGROUND = "sleep 300 >/dev/null 2>&1 & echo $! > child.tmp; mv child.tmp child.pid"  # a process that stays when nobody ends it


def ended(pid):
    """-> True when PID has ended, waiting for that; False when it still runs after HANG_S."""
    try:
        fd = os.pidfd_open(pid)
    except ProcessLookupError:
        return True
    try:
        return bool(select.select([fd], [], [], HANG_S)[0])
    finally:
        os.close(fd)


class _ChildTest(unittest.TestCase):
    """A test whose command leaves the process BACKGROUND in the folder cwd; the cleanup ends it whatever the test did."""

    def setUp(self):
        self.cwd = Path(tracked_mkdtemp(prefix="timed-run-"))
        self.pid_file = self.cwd / "child.pid"
        self.addCleanup(self.end_child)

    def child(self):
        return int(self.pid_file.read_text(encoding="utf-8"))

    def end_child(self):
        if self.pid_file.exists():
            with contextlib.suppress(ProcessLookupError):
                os.kill(self.child(), signal.SIGKILL)


class TimedRunTest(_ChildTest):
    def step(self, code):
        """-> a process that runs CODE with timed_run imported."""
        return subprocess.Popen(
            [sys.executable, "-c", f"import os, sys; sys.path.insert(0, {str(TOOLS)!r}); from pipeline import timed_run; {code}"], cwd=self.cwd
        )

    def test_a_command_that_ended_leaves_no_background_process(self):
        done = timed_run.run(f"{BACKGROUND}; echo out; exit 3", str(self.cwd), {"X": "1"}, HANG_S)
        self.assertEqual((done.returncode, done.stdout), (3, "out\n"))
        self.assertTrue(ended(self.child()))

    def test_the_command_reads_from_an_empty_file_and_not_from_the_pipe_of_the_start_line(self):
        self.assertEqual(timed_run.run("readlink /proc/self/fd/0; cat", str(self.cwd), timeout_s=HANG_S).stdout, "/dev/null\n")

    def test_the_limit_ends_the_whole_group(self):
        limit = 0.25
        while not self.pid_file.exists():  # on a slow host the limit can come before the process is there
            limit *= 2
            self.assertLess(limit, HANG_S, "the command never started")
            with self.assertRaises(subprocess.TimeoutExpired):
                timed_run.run(f"{BACKGROUND}; wait", str(self.cwd), timeout_s=limit)
        self.assertTrue(ended(self.child()))

    def test_a_kill_of_the_process_that_runs_it_ends_the_group_too(self):
        with self.step(f"timed_run.run({BACKGROUND + '; wait'!r}, '.')") as step:
            try:
                end = time.monotonic() + HANG_S
                while not self.pid_file.exists():
                    self.assertLess(time.monotonic(), end, "the command never started")
                    time.sleep(0.02)
            finally:
                step.kill()
        self.assertTrue(ended(self.child()))

    def test_a_kill_before_the_watcher_runs_starts_no_command(self):
        """The step dies at the moment in which the process of the command is there and its watcher is not."""
        code = "from pathlib import Path; timed_run._tied = lambda pgid: (Path('group').write_text(str(pgid)), os.kill(os.getpid(), 9))"
        with self.step(f"{code}; timed_run.run('touch ran', '.')") as step:
            self.assertEqual(step.wait(HANG_S), -signal.SIGKILL)
        self.assertTrue(ended(int((self.cwd / "group").read_text(encoding="utf-8"))))
        self.assertFalse((self.cwd / "ran").exists())


class SetupLimitTest(_ChildTest):
    def setup_all(self, commands, within):
        worktree_setup.run_setup("/a", "s", "t", str(self.cwd), {"worktree_setup": commands}, keep=True, within=within)

    def test_all_commands_share_the_time_of_the_comparison(self):
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            self.setup_all(["sleep 0.3", "sleep 300"], 0.6)
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            self.setup_all(["sleep 300"], 0.0)

    def test_what_a_command_left_running_ends_with_it(self):
        self.setup_all([BACKGROUND], HANG_S)
        self.assertTrue(ended(self.child()))


class CheckoutTest(unittest.TestCase):
    """The throwaway checkout: what a killed one left goes, and a new one has what a job worktree has."""

    def setUp(self):
        self.repo = Path(tracked_mkdtemp(prefix="checkout-"))
        self.tmp = Path(tracked_mkdtemp(prefix="checkout-tmp-"))
        patch = mock.patch.object(tempfile, "tempdir", str(self.tmp))
        patch.start()
        self.addCleanup(patch.stop)
        self.git("init", "-q")
        (self.repo / ".gitignore").write_text("node_modules\nbuilt\n.work\n", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")

    def git(self, *args):
        cmd = ["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args]
        return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout

    def worktrees(self):
        return len(self.git("worktree", "list").splitlines())

    def checkout(self, **kw):
        return plan_testrun.checkout(str(self.repo / ".work" / "s"), str(self.repo), **kw)

    def left_behind(self):
        """-> the temp dir of a checkout whose process is dead."""
        with subprocess.Popen(["true"]) as gone:
            pass
        self.assertFalse(pid_alive(gone.pid))
        left = self.tmp / f"{PLAN_TESTRUN_TMP_PREFIX}{gone.pid}-x"
        left.mkdir()
        self.git("worktree", "add", "-q", "--detach", str(left / plan_testrun.CHECKOUT_DIR))
        return left

    def test_the_checkout_of_a_killed_step_goes_at_the_next_one(self):
        left = self.left_behind()
        mine = self.tmp / f"{PLAN_TESTRUN_TMP_PREFIX}{os.getpid()}-other"  # one that still runs
        mine.mkdir()
        self.assertEqual(self.worktrees(), 2)
        with self.checkout():
            self.assertEqual(self.worktrees(), 2)
        self.assertEqual((left.exists(), mine.exists(), self.worktrees()), (False, True, 1))

    def test_the_machine_cleanup_finds_it_too(self):
        left = self.left_behind()
        self.assertEqual(cleanup.qrun_tmp_dirs(str(self.tmp), time.time() + 10 * 86400), [str(left)])

    def test_it_has_the_shared_folder_the_build_files_and_the_setup_of_a_job_worktree(self):
        (self.repo / "node_modules").mkdir()
        (self.repo / "node_modules" / "dep").write_text("x", encoding="utf-8")
        (self.repo / "built").write_text("b", encoding="utf-8")
        # the setup runs before the link is there, so it cannot write through it
        cfg = {"worktree_setup": ["test ! -e node_modules && cp built made"], "seed_build": ["built"]}
        with mock.patch.object(plan_testrun, "project", return_value=cfg), self.checkout() as wt:
            self.assertTrue(Path(wt, "node_modules", "dep").exists())
            self.assertEqual(Path(wt, "made").read_text(encoding="utf-8"), "b")
        self.assertTrue((self.repo / "node_modules" / "dep").exists())

    def test_a_setup_that_takes_too_long_is_a_checkout_error(self):
        cfg = {"worktree_setup": ["sleep 300"]}
        with mock.patch.object(plan_testrun, "project", return_value=cfg), self.assertRaises(plan_testrun.CheckoutError), self.checkout(within=0.3):
            pass
        self.assertEqual(self.worktrees(), 1)


if __name__ == "__main__":
    unittest.main()
