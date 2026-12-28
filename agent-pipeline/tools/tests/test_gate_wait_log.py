"""pipeline.gate_slots.held logs its waits: the holder of a slot writes who it is into the slot file; a waiter logs one line when it starts to wait (the slot kind and each holder), nothing while it polls, and one line with the seconds waited when it gets a slot; a free slot logs nothing. Polls go through an injected sleep that advances a fake clock; the log sink and the clock are injected too, so no real clock or stderr is read."""

import contextlib
import fcntl
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import gate_slots
from pipeline.configuration import GATE_SLOT_HOLDER_UNKNOWN

POLL_LIMIT = 10  # guard only: a holder that is never released fails the waiter instead of polling forever


class FakeClock:
    """Injected as the `clock` of gate_slots.held: reads `now`, which the injected sleep advances."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class Releasing:
    """Injected as the `sleep` of gate_slots.held: each poll advances the fake clock by `step` seconds; the `release_after`-th poll closes `holder`."""

    def __init__(self, holder, clock, step=0.0, release_after=1):
        self.holder = holder
        self.clock = clock
        self.step = step
        self.release_after = release_after
        self.polls = 0

    def __call__(self, seconds):
        del seconds  # the poll interval is not waited on: the fake clock moves by `step` instead
        self.polls += 1
        if self.polls > POLL_LIMIT:
            raise TimeoutError("gate slot never freed")
        self.clock.now += self.step
        if self.polls == self.release_after:
            self.holder.close()


class GateWaitLogTest(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="gate-wait-log-")
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        self.lines: list[str] = []
        self.clock = FakeClock()
        self.holder = contextlib.ExitStack()
        self.addCleanup(self.holder.close)

    def wait_lines(self):
        return [line for line in self.lines if line.startswith("gate waits")]

    def test_holder_writes_pid_folder_and_start_time_into_its_slot(self):
        with gate_slots.held(1, self.base, log=self.lines.append), open(os.path.join(self.base, "slot-0"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn(f"pid {os.getpid()}", text)
        self.assertIn(f"cwd {os.getcwd()}", text)
        self.assertIn("started ", text)

    def test_waiter_logs_one_line_at_start_naming_each_holder_then_nothing_while_polling(self):
        self.holder.enter_context(gate_slots.held(2, self.base, log=self.lines.append))
        self.holder.enter_context(gate_slots.held(2, self.base, log=self.lines.append))
        sleep = Releasing(self.holder, self.clock, release_after=3)
        with gate_slots.held(2, self.base, sleep=sleep, log=self.lines.append, clock=self.clock):
            pass
        self.assertEqual(sleep.polls, 3)
        self.assertEqual(len(self.wait_lines()), 1)
        self.assertIn("slot-0 held by pid", self.wait_lines()[0])
        self.assertIn("slot-1 held by pid", self.wait_lines()[0])
        self.assertEqual(len(self.lines), 2)  # the wait line, then the got line; no line per poll

    def test_waiter_logs_seconds_waited_when_it_gets_the_slot(self):
        self.holder.enter_context(gate_slots.held(1, self.base, log=self.lines.append))
        sleep = Releasing(self.holder, self.clock, step=2.5, release_after=1)
        with gate_slots.held(1, self.base, sleep=sleep, log=self.lines.append, clock=self.clock):
            pass
        self.assertEqual(self.lines[-1], "gate got a slot after 2.5s")

    def test_free_slot_logs_nothing(self):
        with gate_slots.held(1, self.base, log=self.lines.append, clock=self.clock):
            pass
        self.assertEqual(self.lines, [])

    def test_empty_holder_text_shows_as_unknown_and_the_gate_still_gets_the_slot(self):
        # a holder that took the flock but wrote no text yet: the slot file stays empty
        fd = os.open(os.path.join(self.base, "slot-0"), os.O_RDWR | os.O_CREAT, 0o644)
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.holder.callback(os.close, fd)  # closing the fd drops the flock; the first poll does it
        sleep = Releasing(self.holder, self.clock, release_after=1)
        with gate_slots.held(1, self.base, sleep=sleep, log=self.lines.append, clock=self.clock):
            pass
        self.assertIn("slot-0 held by unknown", self.wait_lines()[0])
        self.assertEqual(self.lines[-1], "gate got a slot after 0.0s")

    def test_unreadable_holder_text_shows_as_unknown(self):
        # a slot file that cannot be opened (missing here) is read as unknown: _holder_text never raises
        missing = os.path.join(self.base, "no-such-slot")
        self.assertEqual(gate_slots._holder_text(missing), GATE_SLOT_HOLDER_UNKNOWN)

    def test_failed_holder_write_frees_the_slot(self):
        # the holder text names the working folder: a deleted one makes the write fail after the flock is taken
        old_cwd = os.getcwd()
        self.addCleanup(os.chdir, old_cwd)
        doomed = os.path.join(self.base, "doomed-cwd")
        os.mkdir(doomed)
        os.chdir(doomed)
        os.rmdir(doomed)
        with self.assertRaises(FileNotFoundError), gate_slots.held(1, self.base, log=self.lines.append):
            pass
        os.chdir(old_cwd)

        def no_wait(seconds):
            raise AssertionError(f"slot still held after a failed write (slept {seconds}s)")

        with gate_slots.held(1, self.base, sleep=no_wait, log=self.lines.append, clock=self.clock):
            pass
        self.assertEqual(self.lines, [])

    def test_heavy_wait_logs_start_and_seconds_with_the_heavy_kind(self):
        self.holder.enter_context(gate_slots.held(0, self.base, heavy_n=1, log=self.lines.append))
        sleep = Releasing(self.holder, self.clock, step=1.0, release_after=2)
        with gate_slots.held(0, self.base, sleep=sleep, heavy_n=1, log=self.lines.append, clock=self.clock):
            pass
        self.assertIn("gate waits for a heavy slot: heavy-0 held by pid", self.wait_lines()[0])
        self.assertEqual(self.lines[-1], "gate got a heavy slot after 2.0s")

    def test_normal_wait_logs_start_and_seconds_with_the_slot_kind(self):
        self.holder.enter_context(gate_slots.held(1, self.base, log=self.lines.append))
        sleep = Releasing(self.holder, self.clock, step=1.5, release_after=2)
        with gate_slots.held(1, self.base, sleep=sleep, log=self.lines.append, clock=self.clock):
            pass
        self.assertIn("gate waits for a slot: slot-0 held by pid", self.wait_lines()[0])
        self.assertEqual(self.lines[-1], "gate got a slot after 3.0s")


if __name__ == "__main__":
    unittest.main()
