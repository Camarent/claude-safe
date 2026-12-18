import os
import signal
import subprocess
import sys
import time
import unittest
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import cli_wave, tmp_sweep
from pipeline.claude_proc import stop_signals
from pipeline.configuration import (
    ACCEPTANCE_TMP_PREFIX,
    CLEANUP_QRUN_TMP_MIN_AGE_S,
    INIT_PID,
    QRUN_TMP_PREFIX,
)
from tests.support.tmpdirs import tracked_mkdtemp

OLD = time.time() - 2 * CLEANUP_QRUN_TMP_MIN_AGE_S  # an mtime past every age cut-off of the sweep


def dead_pid():
    """The pid of a child that has already exited: no live process has it now."""
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def make_old_dir(path):
    os.makedirs(path)
    os.utime(path, (OLD, OLD))
    return path


class SweepTest(unittest.TestCase):
    def setUp(self):
        self.root = tracked_mkdtemp()

    def test_sweep_removes_dead_qrun_and_old_acceptance_dirs_only(self):
        dead = make_old_dir(os.path.join(self.root, f"{QRUN_TMP_PREFIX}{dead_pid()}-x"))
        live = make_old_dir(os.path.join(self.root, f"{QRUN_TMP_PREFIX}{os.getpid()}-y"))
        odd = make_old_dir(os.path.join(self.root, f"{QRUN_TMP_PREFIX}abc-z"))
        acc = make_old_dir(os.path.join(self.root, f"{ACCEPTANCE_TMP_PREFIX}1"))
        fresh = os.path.join(self.root, f"{ACCEPTANCE_TMP_PREFIX}2")
        os.makedirs(fresh)

        removed = tmp_sweep.sweep([self.root, os.path.join(self.root, "missing")])

        self.assertEqual(sorted(removed), sorted([dead, acc]))
        self.assertFalse(os.path.exists(dead))
        self.assertFalse(os.path.exists(acc))
        self.assertTrue(os.path.isdir(live))  # a live pid keeps its dir
        self.assertTrue(os.path.isdir(odd))  # a name of another shape is not ours
        self.assertTrue(os.path.isdir(fresh))  # touched recently: may still be read

    def test_sweeping_sweeps_every_root(self):
        other = tracked_mkdtemp()
        dead = make_old_dir(os.path.join(other, f"{QRUN_TMP_PREFIX}{dead_pid()}-x"))

        with tmp_sweep.sweeping([self.root, other]):
            self.assertFalse(os.path.exists(dead))

    def test_driver_roots_are_qrun_base_and_tempdir_in_order(self):
        other = tracked_mkdtemp()
        with mock.patch.object(cli_wave, "QRUN_TMP_BASE", self.root), mock.patch.object(cli_wave.tempfile, "gettempdir", return_value=other):
            self.assertEqual(cli_wave._sweep_roots(), (self.root, other))

    def test_stop_handler_sweeps_then_exits_with_signal_code(self):
        dead = make_old_dir(os.path.join(self.root, f"{QRUN_TMP_PREFIX}{dead_pid()}-x"))
        handler = tmp_sweep.stop_handler([self.root])

        with self.assertRaises(SystemExit) as ctx:
            handler(signal.SIGTERM, None)

        self.assertEqual(ctx.exception.code, 128 + signal.SIGTERM)
        self.assertFalse(os.path.exists(dead))

    def test_sweeping_sweeps_at_start_and_restores_handlers(self):
        before = signal.getsignal(signal.SIGTERM)
        dead = make_old_dir(os.path.join(self.root, f"{QRUN_TMP_PREFIX}{dead_pid()}-x"))

        with tmp_sweep.sweeping([self.root]):
            self.assertFalse(os.path.exists(dead))
            self.assertNotEqual(signal.getsignal(signal.SIGTERM), before)

        self.assertEqual(signal.getsignal(signal.SIGTERM), before)

    def test_sweeping_leaves_sighup_alone_as_container_init(self):
        before = signal.getsignal(signal.SIGHUP)

        with mock.patch("os.getpid", return_value=INIT_PID), tmp_sweep.sweeping([self.root]):
            self.assertEqual(signal.getsignal(signal.SIGHUP), before)
            self.assertNotEqual(signal.getsignal(signal.SIGTERM), before)

        self.assertEqual(signal.getsignal(signal.SIGHUP), before)

    def test_stop_signals_drop_sighup_only_at_init(self):
        self.assertNotIn(signal.SIGHUP, stop_signals(INIT_PID))
        self.assertIn(signal.SIGHUP, stop_signals(INIT_PID + 1))
        self.assertIn(signal.SIGTERM, stop_signals(INIT_PID))


if __name__ == "__main__":
    unittest.main()
