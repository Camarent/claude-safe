"""The merge wait (poll, _checks_wait) with an injected clock: a pause between two reads (usage-limit sleep, stopped process) does not count as waiting, and a run QUEUED with no start time ends the wait early."""

import json
import os
import sys
import unittest
import unittest.mock as mock
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_base, pr_checks, pr_ops, pr_wait
from pipeline.configuration import CHECKS_TIMEOUT_S, CI_POLL_MARGIN_S, CI_POLL_S, QUEUED_NO_START_S


def R(rc=0, out="", err=""):
    return SimpleNamespace(returncode=rc, stdout=out, stderr=err)


def view(field, value):
    return R(0, json.dumps({field: value}))


class FakeClock:
    """Time moves only when the code sleeps. `jump` seconds are added on top of the first sleep (a usage-limit pause)."""

    def __init__(self, jump=0):
        self.now = 0.0
        self.jump = jump
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds + self.jump
        self.jump = 0


class Runner:
    """First key that prefixes the space-joined command wins; a list is consumed in order (its last answer repeats)."""

    def __init__(self, table):
        self.table = table

    def __call__(self, args, cwd=None, timeout=120):
        line = " ".join(args)
        for k, v in self.table.items():
            if line.startswith(k):
                q = v if isinstance(v, list) else [v]
                return q.pop(0) if len(q) > 1 else q[0]
        return R(0)


OPEN_PR = {
    "gh pr view b --json state": view("state", "OPEN"),
    "gh pr view b --json isDraft": view("isDraft", False),
    "gh pr view b --json headRefOid": view("headRefOid", "sha-b"),
    "gh pr view b --json mergeable": view("mergeable", "MERGEABLE"),
    "gh repo view": R(0, json.dumps({"nameWithOwner": "o/r"})),
    "gh api": R(0, json.dumps({"check_runs": []})),
}


def runs(*rows):
    """`gh run list` answer: (status, startedAt) per workflow run of the PR head."""
    return R(0, json.dumps([{"name": "ci", "status": st, "conclusion": "", "startedAt": at} for st, at in rows]))


class PollPause(unittest.TestCase):
    def test_usage_limit_pause_inside_the_limit_does_not_time_out(self):
        clock = FakeClock(jump=3600)
        answers = iter([None, None, "ready"])
        got = pr_wait.poll(lambda: next(answers), 1800, clock, what="checks of b")
        self.assertEqual(got, "ready")

    def test_slow_read_is_waiting_and_still_times_out_at_the_limit(self):
        clock = FakeClock()
        read_s = 60

        def slow_read():
            clock.now += read_s
            return

        self.assertIsNone(pr_wait.poll(slow_read, 1800, clock, what="checks of b"))
        self.assertLess(clock.now, 1800 + read_s + CI_POLL_S)

    def test_scheduler_jitter_inside_the_margin_does_not_move_the_deadline(self):
        clock = FakeClock(jump=CI_POLL_MARGIN_S)
        self.assertIsNone(pr_wait.poll(lambda: None, 64, clock, what="checks of b"))
        self.assertEqual(len(clock.sleeps), 6)  # a deadline moved by the 5 s overrun would allow a 7th sleep

    def test_steady_polling_still_times_out_at_the_limit(self):
        clock = FakeClock()
        self.assertIsNone(pr_wait.poll(lambda: None, 60, clock, what="checks of b"))
        self.assertEqual(clock.sleeps, [CI_POLL_S] * 6)


class QueuedWithoutStart(unittest.TestCase):
    def setUp(self):
        self.d = "."
        self.clock = FakeClock()

    def merge(self, table, cfg=None):
        run = Runner({**OPEN_PR, **table})
        with mock.patch.object(pr_base, "run", run):
            return pr_ops._merge(self.d, self.d, cfg or {}, "s", "b", self.clock)

    def test_queued_run_with_no_start_time_blocks_early_and_names_the_check(self):
        table = {"gh run list": runs(("queued", ""))}
        with self.assertRaisesRegex(pr_base.BlockedError, "ci of b is QUEUED with no start time"):
            self.merge(table)
        self.assertEqual(sum(self.clock.sleeps), QUEUED_NO_START_S)
        self.assertLess(QUEUED_NO_START_S, CHECKS_TIMEOUT_S)

    def test_pause_before_the_second_queued_read_still_raises_blocked(self):
        self.clock = FakeClock(jump=3600)
        table = {"gh run list": runs(("queued", ""))}
        with self.assertRaisesRegex(pr_base.BlockedError, "ci of b is QUEUED with no start time"):
            self.merge(table)
        self.assertEqual(len(self.clock.sleeps), QUEUED_NO_START_S // CI_POLL_S)

    def test_queued_run_that_started_keeps_waiting_to_the_timeout(self):
        table = {"gh run list": runs(("queued", "2026-12-02T10:00:00Z"))}
        with self.assertRaisesRegex(pr_base.BlockedError, "still pending after the wait"):
            self.merge(table, {"pr_checks_timeout": 60})
        self.assertEqual(sum(self.clock.sleeps), 60)


class ReadyWait(unittest.TestCase):
    """The pr-ready path (_pr_checks with a limit, via ci_wait): same pause rule, and a run QUEUED with no start time blocks early."""

    def wait(self, table, clock, limit=1800):
        run = Runner({**OPEN_PR, **table})
        with mock.patch.object(pr_base, "run", run):
            return pr_checks.pr_checks(".", {}, "b", limit, clock=clock)

    def test_pause_inside_the_limit_does_not_block(self):
        pending = runs(("in_progress", "2026-12-02T10:00:00Z"))
        done = R(0, json.dumps([{"name": "ci", "status": "completed", "conclusion": "success", "startedAt": "2026-12-02T10:00:00Z"}]))
        got = self.wait({"gh run list": [pending, pending, done]}, FakeClock(jump=3600))
        self.assertEqual(got.returncode, 0)

    def test_a_red_job_ends_the_wait_once_the_jobs_that_ran_with_it_are_done(self):
        """Shard 2 was red at 12:10:38 and the workflow ended at 12:17:03: the wait went on to the end of the run."""

        def jobs(**status):
            rows = [{"name": name, "status": st.split("/")[0], "conclusion": st.partition("/")[2]} for name, st in status.items()]
            return R(0, json.dumps({"check_runs": rows}))

        going = runs(("in_progress", "2026-12-02T10:00:00Z"))
        reads = [
            jobs(unit="in_progress", lint="in_progress", cov="queued"),
            jobs(unit="completed/failure", lint="in_progress", cov="queued"),
            jobs(unit="completed/failure", lint="completed/success", cov="in_progress"),
            jobs(unit="completed/failure", lint="completed/success", cov="completed/success"),
        ]
        clock = FakeClock()
        got = self.wait({"gh run list": going, "gh api": reads}, clock)
        self.assertEqual((got.returncode, got.stdout), (1, "unit"))
        self.assertEqual(len(clock.sleeps), 2)

    def test_a_rerun_starts_the_red_wait_over(self):
        """The red job runs again and is green for one read: the jobs of the first red read no longer count."""

        def rows(unit, lint):
            return [{"name": "unit", **unit}, {"name": "lint", **lint}]

        red, going, green = ({"status": s, "conclusion": c} for s, c in (("COMPLETED", "FAILURE"), ("IN_PROGRESS", ""), ("COMPLETED", "SUCCESS")))
        watch = pr_wait.RedWatch()
        other = [{"name": "cov", **going}]
        self.assertFalse(watch.decided(rows(red, going)))
        self.assertFalse(watch.decided(rows(going, green)))
        self.assertFalse(watch.decided(rows(red, green) + other))
        self.assertTrue(watch.decided(rows(red, green)))

    def test_a_cancelled_job_is_no_red_answer(self):
        rows = [{"name": "unit", "status": "completed", "conclusion": "cancelled"}, {"name": "lint", "status": "in_progress", "conclusion": ""}]
        table = {"gh run list": runs(("in_progress", "2026-12-02T10:00:00Z")), "gh api": R(0, json.dumps({"check_runs": rows}))}
        with self.assertRaisesRegex(pr_base.BlockedError, "still running"):
            self.wait(table, FakeClock(), 60)


if __name__ == "__main__":
    unittest.main()
