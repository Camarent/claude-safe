"""Synthetic tests for `wave.py feature` (phase driver): order, planning, stops, done_when. Stage runs and the architect are stubbed."""

import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_wave, cli_wave_status
from pipeline.configuration import tuning
from tests.support.feature_driver import FeatureDriver  # noqa: F401  # KEEP: the import makes pytest collect the driver tests in this module
from tests.support.tmpdirs import tracked_mkdtemp


class PollCap(Exception):
    """Raised by the patched sleep when a follow loop polls past the test cap: the loop did not end."""


class WaveStatusSteps(unittest.TestCase):
    """`wave status` prints the step state of each task, the passed/total count and the running step."""

    def follow_run(self, events, on_poll, cap):
        """-> (rc, stdout, polls): runs `status --follow` on a stage log with the sleep patched; on_poll(n, log) appends the events of poll n."""
        d = tracked_mkdtemp()
        os.makedirs(os.path.join(d, ".work", "s"))
        with open(os.path.join(d, ".work", "s", "TASKS.md"), "w", encoding="utf-8") as f:
            f.write("# Stage: s\nGoal: g\n\n## Tasks\n- task-1 A - review: wave W1\n\n## Graph\nwave 1: task-1\n")
        log = os.path.join(d, ".work", "s", "orch.jsonl")
        with open(log, "w", encoding="utf-8") as f:
            for e in events:
                f.write(json.dumps(e) + "\n")
        polls = []

        def fake_sleep(seconds):
            polls.append(seconds)
            if len(polls) > cap:
                raise PollCap(len(polls))
            with open(log, "a", encoding="utf-8") as f:
                for e in on_poll(len(polls)):
                    f.write(json.dumps(e) + "\n")

        out = StringIO()
        with mock.patch.object(cli_wave_status, "_pause", fake_sleep), redirect_stdout(out):
            rc = cli_wave.cmd_status(cli_wave.argparse.Namespace(dir=d, stage="s", feature=None, follow=True))
        return rc, out.getvalue(), len(polls)

    def test_follow_prints_only_changed_lines_and_ends_when_idle(self):
        start = [{"ev": "dispatch", "task": "task-1", "id": "d", "role": "dev", "agent": "dev", "model": "sonnet"}]

        def on_poll(n):
            if n == 1:
                return [
                    {"ev": "report", "task": "task-1", "id": "d", "role": "dev", "verdict": "DONE"},
                    {"ev": "dispatch", "task": "task-1", "id": "r", "role": "reviewer", "agent": "reviewer", "model": "haiku"},
                ]
            if n == 2:
                return [{"ev": "report", "task": "task-1", "id": "r", "role": "reviewer", "verdict": "PASS"}]
            return []

        rc, out, polls = self.follow_run(start, on_poll, cap=tuning.FOLLOW_IDLE_POLLS + 10)
        self.assertEqual(rc, 0)
        self.assertEqual(polls, 1 + tuning.FOLLOW_IDLE_POLLS)
        self.assertEqual(out.count("passed 0/1"), 1)
        task = "task-1"
        self.assertIn(f"{task} review running", out)
        self.assertIn(f"{task} done", out)
        self.assertIn("passed 1/1", out)

    def test_follow_keeps_polling_while_a_step_runs(self):
        start = [{"ev": "dispatch", "task": "task-1", "id": "d", "role": "dev", "agent": "dev", "model": "sonnet"}]
        with self.assertRaises(PollCap):
            self.follow_run(start, lambda _n: [], cap=tuning.FOLLOW_IDLE_POLLS + 5)

    def test_follow_names_every_step_running_at_once(self):
        start = [{"ev": "dispatch", "task": "task-1", "id": "d1", "role": "dev", "agent": "dev", "model": "sonnet"}]

        def on_poll(n):
            if n == 1:
                return [{"ev": "dispatch", "task": "task-2", "id": "d2", "role": "dev", "agent": "dev", "model": "sonnet"}]
            if n == 2:
                return [
                    {"ev": "report", "task": "task-1", "id": "d1", "role": "dev", "verdict": "DONE"},
                    {"ev": "report", "task": "task-2", "id": "d2", "role": "dev", "verdict": "DONE"},
                ]
            return []

        rc, out, _polls = self.follow_run(start, on_poll, cap=tuning.FOLLOW_IDLE_POLLS + 10)
        self.assertEqual(rc, 0)
        self.assertIn("task-1 dev running", out)
        self.assertIn("task-2 dev running", out)
        self.assertIn("running: dev, dev", out)

    def status_out(self, events, tasks="- task-1 A - review: wave W1\n", graph="wave 1: task-1\n"):
        d = tracked_mkdtemp()
        os.makedirs(os.path.join(d, ".work", "s"))
        with open(os.path.join(d, ".work", "s", "TASKS.md"), "w", encoding="utf-8") as f:
            f.write(f"# Stage: s\nGoal: g\n\n## Tasks\n{tasks}\n## Graph\n{graph}")
        with open(os.path.join(d, ".work", "s", "orch.jsonl"), "w", encoding="utf-8") as f:
            for e in events:
                f.write(json.dumps(e) + "\n")
        out = StringIO()
        with redirect_stdout(out):
            rc = cli_wave.cmd_status(cli_wave.argparse.Namespace(dir=d, stage="s", feature=None))
        self.assertEqual(rc, 0)
        return out.getvalue()

    def test_dev_done_and_reviewer_fail_round_3_is_not_listed_done(self):
        events = [{"ev": "report", "task": "task-1", "id": "d", "role": "dev", "verdict": "DONE"}]
        for i in range(3):
            events.append({"ev": "dispatch", "task": "task-1", "id": f"r{i}", "role": "reviewer", "agent": "reviewer", "model": "haiku"})
            events.append({"ev": "report", "task": "task-1", "id": f"r{i}", "role": "reviewer", "verdict": "FAIL"})
        out = self.status_out(events)
        self.assertIn("round 3, dev retrying", out)
        self.assertNotIn("done", out)
        self.assertIn("passed 0/1", out)
        self.assertNotIn("running:", out)

    def test_a_running_step_is_named_and_the_pass_count_follows_the_done_tasks(self):
        events = [
            {"ev": "dispatch", "task": "task-1", "id": "d", "role": "dev", "agent": "dev", "model": "sonnet"},
            {"ev": "report", "task": "task-1", "id": "d", "role": "dev", "verdict": "DONE"},
            {"ev": "dispatch", "task": "task-1", "id": "r", "role": "reviewer", "agent": "reviewer", "model": "haiku"},
        ]
        out = self.status_out(events)
        self.assertIn("running: review", out)
        self.assertIn("passed 0/1", out)

    def test_merge_steps_are_not_counted_as_tasks(self):
        events = [
            {"ev": "dispatch", "task": "task-1", "id": "d1", "role": "dev", "agent": "dev", "model": "sonnet"},
            {"ev": "report", "task": "task-1", "id": "d1", "role": "dev", "verdict": "DONE"},
            {"ev": "dispatch", "task": "task-1", "id": "r1", "role": "reviewer", "agent": "reviewer", "model": "haiku"},
            {"ev": "report", "task": "task-1", "id": "r1", "role": "reviewer", "verdict": "PASS"},
            {"ev": "dispatch", "task": "task-2", "id": "d2", "role": "dev", "agent": "dev", "model": "sonnet"},
            {"ev": "dispatch", "task": "merge-w1", "id": "m1", "role": "merge", "agent": "merge", "model": "sonnet"},
            {"ev": "report", "task": "merge-w1", "id": "m1", "role": "merge", "verdict": "DONE"},
        ]
        out = self.status_out(events, tasks="- task-1 A - review: wave W1\n- task-2 B - review: wave W1\n", graph="wave 1: task-1, task-2\n")
        self.assertIn("passed 1/2", out)
        self.assertIn("merge-w1 done", out)


if __name__ == "__main__":
    unittest.main()
