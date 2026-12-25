"""The wake checks of the backlog.md loop: one test per decision, the order of the decisions, and the lock probes that take no lock file."""

import fcntl
import os
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

from pipeline.backlog_checks import Wake, WakeFacts, plan_run_held, wake_decision, wave_held
from pipeline.configuration import PLAN_RUN_LOCK, STAGE_LOCK, WORK_DIR
from tests.support.tmpdirs import tracked_mkdtemp


def _facts(**changes) -> WakeFacts:
    """Facts of a wake that starts a batch: no pause, no lock, no batch, one open entry, a clean release checkout."""
    base = WakeFacts(
        paused=False,
        plan_locked=False,
        wave_locked=False,
        batch_open=False,
        open_entries=1,
        blocked_entries=0,
        dirty=False,
        on_release=True,
    )
    return replace(base, **changes)


class DecisionTest(unittest.TestCase):
    def test_paused_exits(self):
        self.assertIs(wake_decision(_facts(paused=True)), Wake.PAUSED)

    def test_plan_run_lock_held_exits(self):
        self.assertIs(wake_decision(_facts(plan_locked=True)), Wake.PLAN_LOCKED)

    def test_wave_lock_held_exits(self):
        self.assertIs(wake_decision(_facts(wave_locked=True)), Wake.WAVE_LOCKED)

    def test_open_batch_resumes(self):
        self.assertIs(wake_decision(_facts(batch_open=True)), Wake.RESUME)

    def test_open_batch_on_foreign_branch_skips_without_resume(self):
        self.assertIs(wake_decision(_facts(batch_open=True, on_release=False, foreign_branch=True)), Wake.FOREIGN_BRANCH)

    def test_no_open_entry_exits(self):
        self.assertIs(wake_decision(_facts(open_entries=0)), Wake.NO_ENTRY)

    def test_only_blocked_entries_exit(self):
        self.assertIs(wake_decision(_facts(open_entries=0, blocked_entries=2)), Wake.ONLY_BLOCKED)

    def test_dirty_checkout_skips(self):
        self.assertIs(wake_decision(_facts(dirty=True)), Wake.DIRTY)

    def test_wrong_branch_skips(self):
        self.assertIs(wake_decision(_facts(on_release=False)), Wake.WRONG_BRANCH)

    def test_clean_release_checkout_with_open_entry_starts(self):
        self.assertIs(wake_decision(_facts()), Wake.START)


class OrderTest(unittest.TestCase):
    def test_paused_wins_over_open_batch(self):
        self.assertIs(wake_decision(_facts(paused=True, batch_open=True)), Wake.PAUSED)

    def test_plan_lock_wins_over_open_batch(self):
        self.assertIs(wake_decision(_facts(plan_locked=True, batch_open=True)), Wake.PLAN_LOCKED)

    def test_wave_lock_wins_over_open_batch(self):
        self.assertIs(wake_decision(_facts(wave_locked=True, batch_open=True)), Wake.WAVE_LOCKED)

    def test_open_batch_resumes_on_dirty_checkout(self):
        self.assertIs(wake_decision(_facts(batch_open=True, dirty=True)), Wake.RESUME)

    def test_open_batch_resumes_off_release_branch(self):
        self.assertIs(wake_decision(_facts(batch_open=True, on_release=False)), Wake.RESUME)

    def test_no_entry_wins_over_dirty_checkout(self):
        self.assertIs(wake_decision(_facts(open_entries=0, dirty=True)), Wake.NO_ENTRY)

    def test_foreign_branch_wins_over_dirty_checkout(self):
        self.assertIs(wake_decision(_facts(batch_open=True, dirty=True, on_release=False, foreign_branch=True)), Wake.FOREIGN_BRANCH)

    def test_dirty_wins_over_wrong_branch(self):
        self.assertIs(wake_decision(_facts(dirty=True, on_release=False)), Wake.DIRTY)


class _Repo(unittest.TestCase):
    """A temp repo root with its WORK_DIR; nothing is locked yet."""

    def setUp(self):
        self.root = Path(tracked_mkdtemp())
        self.work = self.root / WORK_DIR
        self.work.mkdir()

    def _hold(self, lock: Path) -> None:
        """Hold LOCK exclusively from this process until the test ends."""
        lock.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o644)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


class PlanRunProbeTest(_Repo):
    def test_held_plan_run_lock_is_seen(self):
        self._hold(self.work / PLAN_RUN_LOCK)
        self.assertTrue(plan_run_held(self.root))

    def test_free_plan_run_lock_is_not_held(self):
        (self.work / PLAN_RUN_LOCK).write_text("123\nfeat\n")
        self.assertFalse(plan_run_held(self.root))

    def test_probe_takes_no_lock_file(self):
        self.assertFalse(plan_run_held(self.root))
        self.assertFalse((self.work / PLAN_RUN_LOCK).exists())


class WaveProbeTest(_Repo):
    def test_live_driver_of_a_stage_is_seen(self):
        self._hold(self.work / "stage-a" / STAGE_LOCK)
        self.assertTrue(wave_held(self.root))

    def test_no_driver_is_not_held(self):
        self.assertFalse(wave_held(self.root))

    def test_probe_takes_no_lock_file(self):
        self.assertFalse(wave_held(self.root))
        self.assertEqual(list(self.work.iterdir()), [])
