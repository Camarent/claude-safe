"""pipeline.gate_slots.held: N slots cap the gate runs that hold one at once; 0 = no cap; a slot is free again when its holder leaves the with-block. Runners are threads (each opens its own slot file, so flock treats them as separate holders). Polls go through an injected `Spinner` instead of time.sleep: it yields the CPU and reads no clock."""

import functools
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import testrun
from pipeline import gate_slots
from pipeline.configuration import GATE_SLOT_WAIT_MAX_S, GATE_TEST_WORKERS_MIN, OVERLOAD_LOAD_PER_CPU

WAIT_S = 10  # guard only: a barrier or event that never opens fails the test instead of hanging it
SPIN_LIMIT = 1_000_000  # guard only: a slot that never frees fails the waiter instead of spinning forever


class Spinner:
    """Injected as the `sleep` of gate_slots.held: records each poll, sets `blocked` on the first one, and yields the CPU."""

    def __init__(self):
        self.polls = 0
        self.blocked = threading.Event()  # set once some runner has polled, i.e. found every slot taken

    def __call__(self, seconds):
        del seconds  # the poll interval is not waited on: no clock here
        self.polls += 1
        self.blocked.set()
        if self.polls > SPIN_LIMIT:
            raise TimeoutError("gate slot never freed")
        os.sched_yield()


class Gauge:
    """Counts the runners inside their slot and keeps the peak."""

    def __init__(self):
        self.lock = threading.Lock()
        self.active = 0
        self.peak = 0

    def enter(self):
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)

    def leave(self):
        with self.lock:
            self.active -= 1


def run_all(runners):
    """Start every runner thread, join them all, re-raise the first error."""
    errors = []

    def wrap(fn):
        try:
            fn()
        except BaseException as e:  # noqa: BLE001  # KEEP: a thread error must reach the test, not die silently
            errors.append(e)

    threads = [threading.Thread(target=wrap, args=(fn,)) for fn in runners]
    for t in threads:
        t.start()
    for t in threads:
        t.join(WAIT_S * 3)
    if errors:
        raise errors[0]


class TestHeld(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = tmp.name

    def test_one_slot_two_runners_never_overlap(self):
        gauge = Gauge()
        spin = Spinner()
        holding = threading.Event()  # set once the first runner is inside

        def first():
            with gate_slots.held(1, self.base, spin):
                gauge.enter()
                holding.set()
                spin.blocked.wait(WAIT_S)  # keep the slot until the second runner has found it taken
                gauge.leave()

        def second():
            holding.wait(WAIT_S)
            with gate_slots.held(1, self.base, spin):
                gauge.enter()
                gauge.leave()

        run_all([first, second])
        self.assertTrue(spin.blocked.is_set(), "second runner never found the slot taken")
        self.assertEqual(gauge.peak, 1)

    def test_nineteen_runners_three_slots_peak_is_three(self):
        gauge = Gauge()
        spin = Spinner()
        full = threading.Event()  # set once three runners are inside together
        all_started = threading.Barrier(19)  # every runner is about to ask for a slot

        def runner():
            all_started.wait(WAIT_S)
            with gate_slots.held(3, self.base, spin):
                gauge.enter()
                if gauge.active == 3:
                    full.set()
                full.wait(WAIT_S)  # the holders keep their slots until three are in together
                for _ in range(2000):  # yield so an uncapped fourth runner can enter while three hold
                    os.sched_yield()
                gauge.leave()

        run_all([runner] * 19)
        self.assertTrue(full.is_set(), "three runners never held slots at once")
        self.assertEqual(gauge.peak, 3)

    def test_symlinked_slot_file_is_refused_and_target_untouched(self):
        target = os.path.join(self.base, "not-a-slot")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("keep me")
        slot = os.path.join(self.base, "slot-0")
        os.symlink(target, slot)

        with self.assertRaises(OSError):
            gate_slots.try_slot(slot)

        with open(target, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "keep me")

    def test_waiter_wakes_when_a_non_zero_slot_frees(self):
        fds = [gate_slots.try_slot(os.path.join(self.base, f"slot-{i}")) for i in range(3)]
        self.assertNotIn(None, fds)
        self.addCleanup(lambda: [os.close(fd) for fd in fds if fd is not None])
        spin = Spinner()
        entered = threading.Event()

        def waiter():
            with gate_slots.held(3, self.base, spin):
                entered.set()

        w = threading.Thread(target=waiter)
        w.start()
        self.assertTrue(spin.blocked.wait(WAIT_S), "waiter never polled")
        freed = fds[1]
        if freed is None:
            self.fail("slot-1 was not held by the test")
        os.close(freed)  # only slot-1 frees; slot-0 and slot-2 stay held
        fds[1] = None
        self.assertTrue(entered.wait(WAIT_S), "waiter stayed blocked while slot-1 was free")
        w.join(WAIT_S)

    def test_heavy_runners_never_overlap_and_plain_runner_overlaps_heavy(self):
        heavy_gauge = Gauge()
        spin = Spinner()
        heavy_inside = threading.Event()  # set once the first heavy runner holds the heavy slot
        plain_inside = threading.Event()  # set once a plain runner is inside beside the heavy one
        overlap = []

        def first_heavy():
            with gate_slots.held(3, self.base, spin, heavy_n=1):
                heavy_gauge.enter()
                heavy_inside.set()
                plain_inside.wait(WAIT_S)  # a plain runner must enter while this heavy runner holds
                spin.blocked.wait(WAIT_S)  # and the second heavy runner must find the heavy slot taken
                heavy_gauge.leave()

        def plain():
            heavy_inside.wait(WAIT_S)
            with gate_slots.held(3, self.base, spin):
                overlap.append(heavy_gauge.active == 1)
                plain_inside.set()

        def second_heavy():
            heavy_inside.wait(WAIT_S)
            with gate_slots.held(3, self.base, spin, heavy_n=1):
                heavy_gauge.enter()
                heavy_gauge.leave()

        run_all([first_heavy, plain, second_heavy])
        self.assertTrue(spin.blocked.is_set(), "second heavy runner never found the heavy slot taken")
        self.assertEqual(heavy_gauge.peak, 1)
        self.assertEqual(overlap, [True], "plain runner did not overlap the heavy runner")

    def test_heavy_zero_takes_no_heavy_slot(self):
        with gate_slots.held(1, self.base, heavy_n=0):
            pass
        self.assertEqual(os.listdir(self.base), ["slot-0"])  # heavy_n 0 = not heavy: only the normal slot file

    def test_zero_means_no_cap(self):
        with gate_slots.held(0, self.base), gate_slots.held(0, self.base):
            pass
        self.assertEqual(os.listdir(self.base), [])  # no cap: no slot file is made

    def test_slot_is_free_after_its_holder_leaves(self):
        spin = Spinner()
        with gate_slots.held(1, self.base, spin):
            pass
        entered = []

        def third():  # would poll until SPIN_LIMIT if the first holder kept the slot
            with gate_slots.held(1, self.base, spin):
                entered.append(True)

        run_all([third])
        self.assertEqual(entered, [True])

    def test_slot_files_live_in_the_given_folder(self):
        spin = Spinner()
        with gate_slots.held(2, self.base, spin), gate_slots.held(2, self.base, spin):  # the second takes the slot the first left
            self.assertEqual(sorted(os.listdir(self.base)), ["slot-0", "slot-1"])

    def test_slot_dir_is_per_user(self):
        self.assertEqual(os.path.basename(gate_slots.slot_dir()), str(os.getuid()))


class FitCpusTest(unittest.TestCase):
    def test_the_workers_of_all_slots_stay_under_the_overload_load(self):
        for cpus in (4, 8, 16, 64):
            with self.subTest(cpus=cpus):
                got = gate_slots.fit_cpus(100, cpus)
                self.assertLessEqual(got * GATE_TEST_WORKERS_MIN, OVERLOAD_LOAD_PER_CPU * cpus)
                self.assertGreater((got + 1) * GATE_TEST_WORKERS_MIN, OVERLOAD_LOAD_PER_CPU * cpus)

    def test_a_small_host_keeps_one_slot_and_a_lower_setting_wins(self):
        self.assertEqual([gate_slots.fit_cpus(3, n) for n in (None, 1, 2)], [1, 1, 1])
        self.assertEqual((gate_slots.fit_cpus(2, 64), gate_slots.fit_cpus(0, 1)), (2, 0))  # 0 = no cap

    def test_the_gate_runs_take_the_fitted_count(self):
        with mock.patch.object(testrun.os, "cpu_count", return_value=4):
            self.assertEqual(gate_slots.slots_of("", {}).normal, 1)


class SlotLimitsTest(unittest.TestCase):
    def test_a_project_count_is_kept_and_the_default_is_cut_to_the_cpus(self):
        with mock.patch.object(testrun.os, "cpu_count", return_value=4):
            self.assertEqual([gate_slots.slots_of("", {"gate_slots": n}).normal for n in (3, 1, 0)], [3, 1, 0])
            self.assertEqual(gate_slots.slots_of("", {"gate_slots": None}).normal, gate_slots.fit_cpus(gate_slots.GATE_SLOTS_DEFAULT, 4))

    def test_the_wait_for_a_normal_slot_ends_at_max_wait_and_the_run_goes_on(self):
        now = [0.0]
        lines: list[str] = []

        def sleep(seconds):
            now[0] += 100 * seconds

        with tempfile.TemporaryDirectory() as base, gate_slots.held(1, base=base):
            with gate_slots.held(1, base=base, sleep=sleep, clock=lambda: now[0], log=lines.append, budget=gate_slots.WaitBudget(600)):
                self.assertGreaterEqual(now[0], 600)
            self.assertIn("runs without a slot", lines[-1])

    def test_all_test_lines_of_one_step_share_one_wait_budget_heavy_slot_included(self):
        now = [0.0]

        def sleep(seconds):
            now[0] += 100 * seconds

        real = gate_slots.held
        lines = mock.Mock()
        with tempfile.TemporaryDirectory() as base, real(1, base=base, heavy_n=1):
            held = functools.partial(real, base=base, sleep=sleep, clock=lambda: now[0], log=lines)
            slots = gate_slots.slots_of("Heavy: yes", {"gate_slots": 1})
            with mock.patch.object(gate_slots, "held", held):
                red, _notes = testrun.run_merged_lines(base, ["true", "true a", "true b"], testrun._run_group, slots, {})
        self.assertIsNone(red)
        self.assertGreaterEqual(now[0], GATE_SLOT_WAIT_MAX_S)
        self.assertLess(now[0], GATE_SLOT_WAIT_MAX_S * 1.2)


if __name__ == "__main__":
    unittest.main()
