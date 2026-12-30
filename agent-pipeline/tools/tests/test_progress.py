"""Synthetic test of the one-line status."""

import io
import json
import os
import re
import sys
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_wave, cli_wave_status, fixer_hook, progress
from pipeline.configuration import EV_FIXER_RUN, EV_SESSION, EXIT_BLOCKED, EXIT_OK, FIXES_DIR, METRICS_LOG
from pipeline.ctx import Ctx
from pipeline.util import read_jsonl
from tests.support.tmpdirs import tracked_mkdtemp


def _run_steps(c, wave, steps):
    """One run of cli_wave.run_loop with driver.run_slots standing in: it asks once for the wave, admits the batch (that is where the status line prints), runs `steps(c)` (the steps' writes), and the run ends done."""

    def run_slots(ctx, ask, admit):  # the limits are not under test here
        r = ask()
        for d in r.get("dispatches", []):
            admit(d)
        steps(ctx)
        return {"action": "done", "message": ""}

    a = SimpleNamespace(stage="F/phases/02-b", dir=c.dir, max_budget_usd=None, max_dispatches=100, max_sessions=1000)
    with (
        mock.patch.object(cli_wave.driver, "run_slots", side_effect=run_slots),
        mock.patch.object(cli_wave.driver, "orch_inproc", return_value={"action": "dispatch", "dispatches": wave}),
    ):
        return cli_wave.run_loop(a, c)


def form(line):
    """LINE with every figure (or its `<n>` placeholder) and the phase name replaced: what is left is the form of a status line."""
    return re.sub(r"\d+(\.\d+)?|<\w+>", "0", re.sub(r"\d\d-\w+", "PHASE", line))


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
        self.assertEqual(line, "[p2/3 02-b] task-3, task-4 · tasks 1/5 done · dev×2 · planned 7 Sonnet/Opus calls · $0.40 · feature $0.00 (fixer $0.00, 0%)")
        practice = (Path(__file__).resolve().parents[2] / "practices" / "orch-pipeline.md").read_text(encoding="utf-8")
        for name, text in (("practice", practice), ("docstring", progress.status_line.__doc__ or "")):
            with self.subTest(example=name):  # the example has the fields of the printed line, in its order: only names and figures differ
                example = re.search(r"`(\[p[\d<].*?)`", text)
                assert example is not None
                self.assertEqual(form(example[1]), form(line))
        self.assertIn("final-test", progress.status_line(c, [{"id": "a4", "agent": "script"}]))  # a stage-end step shows its id
        plain = os.path.join(d, ".work", "plain")
        os.makedirs(plain)
        open(os.path.join(plain, "TASKS.md"), "w").close()
        self.assertTrue(progress.status_line(Ctx(SimpleNamespace(stage="plain", dir=d)), []).startswith("[plain]"))  # an ordinary stage: just its name


class FeatureCostInStatusLine(unittest.TestCase):
    def test_feature_total_counts_each_phase_planning_and_fixer_row_once(self):
        d = tracked_mkdtemp()
        feat = os.path.join(d, ".work", "F")
        stage = os.path.join(feat, "phases", "02-b")
        os.makedirs(stage)
        os.makedirs(os.path.join(feat, "phases", "01-a"))
        open(os.path.join(stage, "TASKS.md"), "w").close()
        with open(os.path.join(feat, "metrics.jsonl"), "w") as f:  # planning sessions sit in the feature's own log
            f.write(json.dumps({"ev": "session", "id": "s", "agent": "dev", "model": "m", "cost_usd": 0.2}) + "\n")
        with open(os.path.join(feat, "phases", "01-a", "metrics.jsonl"), "w") as f:
            f.write(json.dumps({"ev": "session", "id": "s", "agent": "dev", "model": "m", "cost_usd": 0.3}) + "\n")
        with open(os.path.join(stage, "metrics.jsonl"), "w") as f:
            f.write(json.dumps({"ev": "session", "id": "s", "agent": "dev", "model": "m", "cost_usd": 0.4}) + "\n")
            f.write(json.dumps({"ev": "fixer_run", "cost_usd": 0.1}) + "\n")
        c = Ctx(SimpleNamespace(stage="F/phases/02-b", dir=d))
        self.assertTrue(progress.status_line(c, []).endswith("· $0.40 · feature $1.00 (fixer $0.10, 10%)"))

    def test_fixer_run_from_supervise_shows_same_cost_in_row_and_line(self):
        d = tracked_mkdtemp()
        feat = os.path.join(d, ".work", "F")
        stage = os.path.join(feat, "phases", "02-b")
        os.makedirs(stage)
        open(os.path.join(stage, "TASKS.md"), "w").close()
        with open(os.path.join(stage, METRICS_LOG), "w") as f:
            f.write(json.dumps({"ev": EV_SESSION, "id": "s", "agent": "dev", "model": "m", "cost_usd": 0.4}) + "\n")
        codes = [EXIT_BLOCKED, EXIT_OK]
        os.makedirs(os.path.join(stage, FIXES_DIR))
        with open(fixer_hook.report_path(stage, "a1"), "w", encoding="utf-8") as fh:
            fh.write("ask id: a1\nstep: s1\ncause: code\nstatus: fixed\nproof command: pytest\n\nbody\n")
        usage = {"input": 10, "output": 5, "cache_read": 3, "cache_write": 2, "cost_usd": 0.5}

        def fake_fixer(stage_dir, asks, reports, brief=""):
            return usage

        fixer_hook.supervise(
            stage,
            stage,
            lambda: codes.pop(0),
            fake_fixer,
            lambda stage_dir: ["a1"],
            fixer_hook.FixerSettings(enabled=True, max_runs=1),
            fixer_hook.record_to_stage,
        )
        rows = [r for r in read_jsonl(os.path.join(stage, METRICS_LOG)) if r["ev"] == EV_FIXER_RUN]
        self.assertEqual(rows[0]["cost_usd"], 0.5)
        self.assertEqual(rows[0]["tokens"], 20)
        c = Ctx(SimpleNamespace(stage="F/phases/02-b", dir=d))
        self.assertTrue(progress.status_line(c, []).endswith("· feature $0.90 (fixer $0.50, 56%)"))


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

        def fake_run_wave_steps(ctx):
            with open(ctx.log, "a") as f:
                f.write(json.dumps({"ev": "dispatch", "id": "a2", "task": "u7", "role": "dev"}) + "\n")
                f.write(json.dumps({"ev": "report", "id": "a2", "task": "u7", "role": "reviewer", "verdict": "PASS"}) + "\n")

        out = io.StringIO()
        with redirect_stdout(out):
            _run_steps(c, [{"id": "a2", "agent": "dev"}], fake_run_wave_steps)
        lines = out.getvalue().splitlines()
        self.assertTrue(lines[0].startswith("[p2/3 02-b]"))  # the status line comes first
        self.assertEqual(lines[1:3], ["u7 dispatch dev", "u7 report reviewer PASS"])  # only this wave's events, not task-0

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

    def test_event_prints_while_the_wave_steps_still_run_and_each_line_once(self):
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

        def fake_run_wave_steps(ctx):
            with open(ctx.log, "a") as f:
                f.write(json.dumps({"ev": "dispatch", "id": "a1", "task": "u7", "role": "dev"}) + "\n")
            printed_in_time.append(out.printed.wait(5))  # the poll thread prints the first line before this wave returns; 5 s only guards a hang
            seen_before_return.append(out.getvalue())
            with open(ctx.log, "a") as f:
                f.write(json.dumps({"ev": "report", "id": "a1", "task": "u7", "role": "reviewer", "verdict": "PASS"}) + "\n")

        with (
            mock.patch.object(cli_wave_status, "FOLLOW_INTERVAL_S", 0.001),
            redirect_stdout(out),
        ):
            _run_steps(c, [{"id": "a1", "agent": "dev"}], fake_run_wave_steps)
        self.assertTrue(printed_in_time[0])
        self.assertIn("u7 dispatch dev", seen_before_return[0])
        self.assertEqual(out.getvalue().splitlines()[1:3], ["u7 dispatch dev", "u7 report reviewer PASS"])  # each line printed exactly once

    def test_live_poll_thread_ends_and_prints_remaining_when_a_wave_step_raises(self):
        c = self._stage_ctx(tracked_mkdtemp())
        out = io.StringIO()
        threads_before = threading.active_count()

        def failing_run_wave_steps(ctx):
            with open(ctx.log, "a") as f:
                f.write(json.dumps({"ev": "dispatch", "id": "a1", "task": "u7", "role": "dev"}) + "\n")
            raise RuntimeError("wave broke")

        with redirect_stdout(out), self.assertRaises(RuntimeError):
            _run_steps(c, [{"id": "a1", "agent": "dev"}], failing_run_wave_steps)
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
