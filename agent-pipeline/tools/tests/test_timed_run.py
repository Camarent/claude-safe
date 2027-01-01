"""timed_run: nothing a command starts stays, whatever ends the command or the process that runs it; and the throwaway checkout that a kill leaves behind."""

import os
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

WAIT_S = 20.0
BACKGROUND = "sleep 300 >/dev/null 2>&1 & echo $! > child.pid"  # a process that stays when nobody ends it


def running(pid):
    """-> True while PID runs; a killed one that nobody has collected yet does not."""
    try:
        return Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rsplit(")", 1)[1].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError):  # the second: it ended between the open and the read
        return False


class TimedRunTest(unittest.TestCase):
    def setUp(self):
        self.cwd = Path(tracked_mkdtemp(prefix="timed-run-"))

    def child(self):
        """-> the pid in child.pid, once it is there. The child is killed at the end of the test at the latest."""
        end = time.monotonic() + WAIT_S
        path = self.cwd / "child.pid"
        while not (path.exists() and path.read_text(encoding="utf-8").strip()):
            self.assertLess(time.monotonic(), end, "the command never started")
            time.sleep(0.02)
        pid = int(path.read_text(encoding="utf-8"))
        self.addCleanup(lambda: running(pid) and os.kill(pid, signal.SIGKILL))
        return pid

    def assert_ends(self, pid):
        end = time.monotonic() + WAIT_S
        while running(pid):
            self.assertLess(time.monotonic(), end, f"{pid} still runs")
            time.sleep(0.02)

    def test_a_command_that_ended_leaves_no_background_process(self):
        done = timed_run.run(f"{BACKGROUND}; echo out; exit 3", str(self.cwd), {"X": "1"}, WAIT_S)
        self.assertEqual((done.returncode, done.stdout), (3, "out\n"))
        self.assert_ends(self.child())

    def test_the_limit_ends_the_whole_group(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            timed_run.run(f"{BACKGROUND}; wait", str(self.cwd), timeout_s=0.5)
        self.assert_ends(self.child())

    def test_a_kill_of_the_process_that_runs_it_ends_the_group_too(self):
        code = f"import sys; sys.path.insert(0, {str(TOOLS)!r}); from pipeline import timed_run; timed_run.run({BACKGROUND + '; wait'!r}, {str(self.cwd)!r})"
        with subprocess.Popen([sys.executable, "-c", code]) as step:
            pid = self.child()
            self.assertTrue(running(pid))
            step.kill()
        self.assert_ends(pid)


class SetupLimitTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tracked_mkdtemp(prefix="setup-limit-"))

    def setup_all(self, commands, within):
        worktree_setup.run_setup("/a", "s", "t", str(self.root), {"worktree_setup": commands}, keep=True, within=within)

    def test_all_commands_share_the_time_of_the_comparison(self):
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            self.setup_all(["sleep 0.3", "sleep 300"], 0.6)
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            self.setup_all(["sleep 300"], 0.0)

    def test_what_a_command_left_running_ends_with_it(self):
        self.setup_all([BACKGROUND], WAIT_S)
        pid = int((self.root / "child.pid").read_text(encoding="utf-8"))
        end = time.monotonic() + WAIT_S
        while running(pid):
            self.assertLess(time.monotonic(), end)
            time.sleep(0.02)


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
