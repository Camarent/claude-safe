"""The process checks of the tests give an answer, not an error, when the process ends while they look."""

import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.support.pid_state import kill_if_alive, pid_gone, pid_gone_within
from tests.support.tmpdirs import tracked_mkdtemp

PID = 4321


class PidGoneTest(unittest.TestCase):
    def sleeper(self):
        """A child that runs until the test ends or kills it."""
        child = subprocess.Popen(["sleep", "60"])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        return child

    def test_a_running_process_is_not_gone(self):
        child = self.sleeper()
        self.assertFalse(pid_gone(child.pid))
        self.assertFalse(pid_gone_within(child.pid, 0))

    def test_a_killed_process_is_gone_before_and_after_it_is_reaped(self):
        child = self.sleeper()
        kill_if_alive(child.pid)
        self.assertTrue(pid_gone_within(child.pid, 10))  # a zombie: only wait() below reaps it
        child.wait()
        self.assertTrue(pid_gone(child.pid))
        kill_if_alive(child.pid)  # already gone: no error

    def test_a_process_that_ends_between_open_and_read_is_gone(self):
        with mock.patch.object(Path, "read_text", side_effect=ProcessLookupError(3, "No such process")):
            self.assertTrue(pid_gone(PID))

    def test_a_process_that_ends_before_the_open_is_gone(self):
        self.assertTrue(pid_gone(PID, proc=Path(tracked_mkdtemp())))

    def test_the_state_is_read_behind_a_command_name_with_a_parenthesis(self):
        proc = Path(tracked_mkdtemp())
        (proc / str(PID)).mkdir()
        for state, gone in (("S", False), ("Z", True)):
            with self.subTest(state=state):
                (proc / str(PID) / "stat").write_text(f"{PID} (a) Z b) {state} 1 1 1\n", encoding="utf-8")
                self.assertEqual(pid_gone(PID, proc=proc), gone)


if __name__ == "__main__":
    unittest.main()
