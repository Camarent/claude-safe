"""Synthetic test of the one-line status."""

import io
import json
import os
import sys
import threading
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_wave, cli_wave_status, progress
from pipeline.ctx import Ctx
from tests.support.tmpdirs import tracked_mkdtemp


class StatusLine(unittest.TestCase):
    def test_wave_task_counts_agents_and_phase_position(self):
        d = tracked_mkdtemp()
        feat = os.path.join(d, ".work", "F")
        stage = os.path.join(feat, "phases", "02-b")
        os.makedirs(stage)
        with open(os.path.join(feat, "Plan.md"), "w") as f:
            f.write(
                "## Phases\n| dir | goal | done | deps | paths | status |\n|---|---|---|---|---|---|\n"
                + "".join(f"| {n} | g | true | | src/{n} | todo |\n" for n in ("01-a", "02-b", "03-c"))
            )
        with open(os.path.join(stage, "TASKS.md"), "w") as f:
            f.write(
                "| task | what | owner | price | review |\n|---|---|---|---|---|\n"
                + "".join(f"| task-{i} | x | dev | 1 | wave {1 if i < 3 else 2}, haiku |\n" for i in range(1, 6))
                + "\n## Graph\nwave 1: task-1, task-2 | wave 2: task-3, task-4, task-5\n"
            )
        ev = [
            {"ev": "dispatch", "id": "a1", "task": "task-1", "role": "dev"},
            {"ev": "report", "id": "a1", "task": "task-1", "role": "reviewer", "verdict": "PASS"},
            {"ev": "dispatch", "id": "a2", "task": "task-3", "role": "dev"},
            {"ev": "dispatch", "id": "a3", "task": "task-4", "role": "dev"},
            {"ev": "dispatch", "id": "a4", "task": "final-test", "role": "script"},
        ]
        with open(os.path.join(stage, "orch.jsonl"), "w") as f:
            f.write("".join(json.dumps(e) + "\n" for e in ev))
        c = Ctx(SimpleNamespace(stage="F/phases/02-b", dir=d))
        c.disp = 7
        c.cost = 0.4
        line = progress.status_line(c, [{"id": "a2", "agent": "dev"}, {"id": "a3", "agent": "dev"}])
        self.assertEqual(line, "[p2/3 02-b] wave 2/2 · tasks 1/5 done · dev×2 · planned 7 Sonnet/Opus calls · $0.40")
        self.assertIn("final-test", progress.status_line(c, [{"id": "a4", "agent": "script"}]))  # a stage-end step shows its id
        plain = os.path.join(d, ".work", "plain")
        os.makedirs(plain)
        open(os.path.join(plain, "TASKS.md"), "w").close()
        self.assertTrue(progress.status_line(Ctx(SimpleNamespace(stage="plain", dir=d)), []).startswith("[plain]"))  # an ordinary stage: just its name


class EventLine(unittest.TestCase):
    def test_dispatch_report_merge_and_push_events_one_line_each(self):
        self.assertEqual(progress.event_line({"ev": "dispatch", "id": "a1", "task": "t3", "role": "dev"}), "t3 dispatch dev")
        self.assertEqual(
            progress.event_line({"ev": "report", "id": "a2", "task": "t3", "role": "reviewer", "verdict": "PASS"}),
            "t3 report reviewer PASS",
        )
        self.assertEqual(
            progress.event_line({"ev": "report", "id": "merge-w1", "role": "script", "verdict": "FAIL"}),
            "merge-w1 report script FAIL",
        )  # a merge step has no task: its id shows
        self.assertEqual(progress.event_line({"ev": "dispatch", "id": "pr-push-w1", "role": "script"}), "pr-push-w1 dispatch script")
        self.assertEqual(progress.event_line({"ev": "skip", "id": "a3", "task": "t5", "role": "dev"}), "t5 skip dev")

    def test_event_lines_skip_other_events(self):
        evs = [
            {"ev": "setup", "task": "t1"},
            {"ev": "dispatch", "id": "a1", "task": "t1", "role": "dev"},
            {"ev": "merge_residue_reset", "files": []},
        ]
        self.assertEqual(progress.event_lines(evs), ["t1 dispatch dev"])


class RunWaveEvents(unittest.TestCase):
    def test_run_wave_prints_only_the_events_this_wave_appended(self):
        d = tracked_mkdtemp()
        feat = os.path.join(d, ".work", "F")
        stage = os.path.join(feat, "phases", "02-b")
        os.makedirs(stage)
        with open(os.path.join(feat, "Plan.md"), "w") as f:
            f.write(
                "## Phases\n| dir | goal | done | deps | paths | status |\n|---|---|---|---|---|---|\n"
                + "".join(f"| {n} | g | true | | src/{n} | todo |\n" for n in ("01-a", "02-b", "03-c"))
            )
        with open(os.path.join(stage, "TASKS.md"), "w") as f:
            f.write("| task | what | owner | price | review |\n|---|---|---|---|---|\n| u7 | x | dev | 1 | wave 1, haiku |\n")
        with open(os.path.join(stage, "orch.jsonl"), "w") as f:
            f.write(json.dumps({"ev": "dispatch", "id": "old1", "task": "task-0", "role": "dev"}) + "\n")
        c = Ctx(SimpleNamespace(stage="F/phases/02-b", dir=d))

        def fake_do_wave(ctx, ds):
            with open(ctx.log, "a") as f:
                f.write(json.dumps({"ev": "dispatch", "id": "a2", "task": "u7", "role": "dev"}) + "\n")
                f.write(json.dumps({"ev": "report", "id": "a2", "task": "u7", "role": "reviewer", "verdict": "PASS"}) + "\n")

        out = io.StringIO()
        with mock.patch.object(cli_wave.driver, "do_wave", side_effect=fake_do_wave), redirect_stdout(out):
            cli_wave._run_wave(c, [{"id": "a2", "agent": "dev"}])
        lines = out.getvalue().splitlines()
        self.assertTrue(lines[0].startswith("[p2/3 02-b]"))  # the status line comes first
        self.assertEqual(lines[1:], ["u7 dispatch dev", "u7 report reviewer PASS"])  # only this wave's events, not task-0

    def _stage_ctx(self, d):
        feat = os.path.join(d, ".work", "F")
        stage = os.path.join(feat, "phases", "02-b")
        os.makedirs(stage)
        with open(os.path.join(feat, "Plan.md"), "w") as f:
            f.write(
                "## Phases\n| dir | goal | done | deps | paths | status |\n|---|---|---|---|---|---|\n"
                + "".join(f"| {n} | g | true | | src/{n} | todo |\n" for n in ("01-a", "02-b", "03-c"))
            )
        with open(os.path.join(stage, "TASKS.md"), "w") as f:
            f.write("| task | what | owner | price | review |\n|---|---|---|---|---|\n| u7 | x | dev | 1 | wave 1, haiku |\n")
        open(os.path.join(stage, "orch.jsonl"), "w").close()
        return Ctx(SimpleNamespace(stage="F/phases/02-b", dir=d))

    def test_event_prints_while_do_wave_still_runs_and_each_line_once(self):
        c = self._stage_ctx(tracked_mkdtemp())

        class _WatchedOut(io.StringIO):  # sets `printed` the moment the first event line is written
            def __init__(self):
                super().__init__()
                self.printed = threading.Event()

            def write(self, s):
                n = super().write(s)
                if "u7 dispatch dev" in self.getvalue():
                    self.printed.set()
                return n

        out = _WatchedOut()
        seen_before_return = []
        printed_in_time = []

        def fake_do_wave(ctx, ds):
            with open(ctx.log, "a") as f:
                f.write(json.dumps({"ev": "dispatch", "id": "a1", "task": "u7", "role": "dev"}) + "\n")
            printed_in_time.append(out.printed.wait(5))  # the poll thread prints the first line before this wave returns; 5 s only guards a hang
            seen_before_return.append(out.getvalue())
            with open(ctx.log, "a") as f:
                f.write(json.dumps({"ev": "report", "id": "a1", "task": "u7", "role": "reviewer", "verdict": "PASS"}) + "\n")

        with (
            mock.patch.object(cli_wave_status, "FOLLOW_INTERVAL_S", 0.001),
            mock.patch.object(cli_wave.driver, "do_wave", side_effect=fake_do_wave),
            redirect_stdout(out),
        ):
            cli_wave._run_wave(c, [{"id": "a1", "agent": "dev"}])
        self.assertTrue(printed_in_time[0])
        self.assertIn("u7 dispatch dev", seen_before_return[0])
        self.assertEqual(out.getvalue().splitlines()[1:], ["u7 dispatch dev", "u7 report reviewer PASS"])  # each line printed exactly once

    def test_live_poll_thread_ends_and_prints_remaining_when_do_wave_raises(self):
        c = self._stage_ctx(tracked_mkdtemp())
        out = io.StringIO()
        threads_before = threading.active_count()

        def failing_do_wave(ctx, ds):
            with open(ctx.log, "a") as f:
                f.write(json.dumps({"ev": "dispatch", "id": "a1", "task": "u7", "role": "dev"}) + "\n")
            raise RuntimeError("wave broke")

        with mock.patch.object(cli_wave.driver, "do_wave", side_effect=failing_do_wave), redirect_stdout(out), self.assertRaises(RuntimeError):
            cli_wave._run_wave(c, [{"id": "a1", "agent": "dev"}])
        self.assertEqual(threading.active_count(), threads_before)  # the poll thread is joined
        self.assertIn("u7 dispatch dev", out.getvalue())  # the event appended before the raise still prints

    def test_merge_and_push_step_events_each_print_one_line(self):
        evs = [
            {"ev": "report", "id": "merge-w1", "role": "script", "verdict": "FAIL"},
            {"ev": "dispatch", "id": "pr-push-w1", "role": "script"},
        ]
        self.assertEqual(progress.event_lines(evs), ["merge-w1 report script FAIL", "pr-push-w1 dispatch script"])


if __name__ == "__main__":
    unittest.main()
