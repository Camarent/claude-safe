"""Behaviour pins on the cli_wave helpers (task states, phase labels, ask-text parsing) on small fixtures."""

import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import cli_orch, cli_wave, cli_wave_ask, cli_wave_status, driver
from tests.support.tmpdirs import tracked_mkdtemp


class BehaviourPins(unittest.TestCase):
    def test_task_states_done_by_skip_and_merge_retry(self):
        evs = [
            {"ev": "skip", "task": "build-a"},
            {"ev": "dispatch", "task": "merge-b1"},
            {"ev": "skip", "task": "merge-b1-2"},
        ]
        self.assertEqual(
            cli_wave_status._task_states(evs),
            {"build-a": "done", "merge-b1": "done", "merge-b1-2": "done"},
        )

    def test_phase_label_three_states(self):
        self.assertEqual(cli_wave_status._phase_label({"dir": "02-build"}, True), "planned")
        self.assertEqual(cli_wave_status._phase_label({"dir": "02-build"}, False), "not planned yet")
        self.assertEqual(
            cli_wave_status._phase_label({"dir": "05-finish"}, False),
            "closing phase (tests, audits, merge, push, cleanup, retro)",
        )

    def test_ask_entries_counts_repeated_ask_with_paths_ignored(self):
        msg = "merge-b1: FAIL but no conflict in `a.md`\nmerge-b1: FAIL but no conflict in `b.md`\n"
        self.assertEqual(
            cli_wave_ask._ask_entries(msg),
            [("merge-b1", "FAIL but no conflict in `a.md`", "merge-b1: FAIL but no conflict in `a.md`", 2)],
        )

    def test_escape_nonprintable_escapes_format_and_control_keeps_tab(self):
        self.assertEqual(cli_wave_ask._escape_nonprintable("a\tb\u200bc\x01"), "a\tb\\u200Bc\\u0001")

    def test_ask_tail_without_report_path(self):
        self.assertEqual(cli_wave_ask._ask_tail("step: cause"), "error tail: none, the ask names no report file")

    def test_ask_tail_last_lines_of_named_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "r.md")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("".join(f"l{i}\n" for i in range(1, 8)))
            got = cli_wave_ask._ask_tail(f"step: cause see {path}")
        self.assertEqual(got, f"error tail, {path}:\n" + "\n".join(f"    l{i}" for i in range(3, 8)))


class FeatureStatusTasks(unittest.TestCase):
    """`_feature_status` lists the tasks of a phase for both plan forms, and steps outside the tasks apart from them."""

    def feature_out(self, tasks_text, events):
        d = tracked_mkdtemp()
        feat = os.path.join(d, ".work", "F")
        stage = os.path.join(feat, "phases", "01-a")
        os.makedirs(stage)
        with open(os.path.join(feat, "Plan.md"), "w", encoding="utf-8") as f:
            f.write("## Phases\n| dir | goal | done | deps | paths | status |\n|---|---|---|---|---|---|\n| 01-a | g | true | | src/a | todo |\n")
        with open(os.path.join(stage, "TASKS.md"), "w", encoding="utf-8") as f:
            f.write(tasks_text)
        with open(os.path.join(stage, "orch.jsonl"), "w", encoding="utf-8") as f:
            f.writelines(json.dumps(e) + "\n" for e in events)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            found = cli_wave_status._feature_status(SimpleNamespace(dir=d, stage="F", feature=None))
        self.assertTrue(found)
        return out.getvalue()

    def test_graph_depends_plan_without_wave_line_lists_its_tasks(self):
        text = "Graph: depends\n\n- task-1 first\n- task-2 second\n  Depends: task-1\n"
        out = self.feature_out(text, [{"ev": "skip", "task": "task-1"}])
        self.assertIn("overview: 1/2 planned tasks done, 1 left", out)
        self.assertIn("tasks (2 tasks): task-1 done, task-2 todo", out)

    def test_old_wave_plan_lists_tasks_and_counts_merge_steps_apart(self):
        text = "- task-1 first\n- task-2 second - depends: task-1\n\n## Graph\nGraph: depends\n"
        events = [
            {"ev": "skip", "task": "task-1"},
            {"ev": "dispatch", "task": "merge-b1", "id": "m", "role": "merge"},
            {"ev": "report", "task": "merge-b1", "id": "m", "role": "merge", "verdict": "DONE"},
        ]
        out = self.feature_out(text, events)
        self.assertIn("overview: 1/2 planned tasks done, 1 left", out)
        self.assertIn("tasks (2 tasks): task-1 done, task-2 todo", out)
        self.assertIn("   merge-b1 done", out)
        self.assertNotIn("merge-b1 todo", out)


class OrchInprocOutput(unittest.TestCase):
    """The in-process `next`: a step thread's line reaches the real stream; the captured error tail is the call's own."""

    def _next_while_thread_prints(self, fake_main, line):
        """Run orch_inproc("next") with fake_main as cli_orch.main; a second thread prints `line` while the call is in flight."""
        in_flight = threading.Event()  # set by the fake once the call runs: the printer waits for it
        printed = threading.Event()

        def printer():
            in_flight.wait(5)
            print(line, flush=True)
            printed.set()

        def fake(_argv):
            in_flight.set()
            printed.wait(5)  # the call is slow: the other thread prints during it
            return fake_main()

        worker = threading.Thread(target=printer)
        worker.start()
        try:
            with mock.patch.object(cli_orch, "main", side_effect=fake):
                return driver.orch_inproc("next", "stg", "/nonexistent")
        finally:
            worker.join()

    def test_thread_line_during_next_reaches_real_stdout(self):
        real = io.StringIO()
        with contextlib.redirect_stdout(real):
            r = self._next_while_thread_prints(lambda: {"action": "done"}, "script heartbeat: 10s of 60s, still running")
        self.assertEqual(r, {"action": "done"})
        self.assertIn("script heartbeat: 10s of 60s, still running", real.getvalue())

    def test_failed_next_error_tail_is_the_error_not_a_heartbeat(self):
        def boom():
            raise RuntimeError("state file corrupt")

        real = io.StringIO()
        with contextlib.redirect_stdout(real):
            r = self._next_while_thread_prints(boom, "script heartbeat: 10s of 60s, still running")
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("state file corrupt", r["message"])
        self.assertNotIn("heartbeat", r["message"])


class LiveEventsEmit(unittest.TestCase):
    """_LiveEvents._emit: an event counts as printed only once its line reached the stream."""

    def test_failed_write_is_retried_not_double_counted(self):
        d = tracked_mkdtemp()
        log = os.path.join(d, "orch.jsonl")
        with open(log, "w", encoding="utf-8") as f:
            f.write(json.dumps({"ev": "dispatch", "task": "build-a"}) + "\n")
            f.write(json.dumps({"ev": "dispatch", "task": "build-b"}) + "\n")

        class FlakyOut(io.StringIO):
            fail_next = True

            def write(self, s):
                if self.fail_next:
                    self.fail_next = False
                    raise OSError("stream gone")
                return super().write(s)

        out = FlakyOut()
        live = cli_wave._LiveEvents(log, printed=0, out=out)
        with self.assertRaises(OSError):
            live._emit(quiet=False)
        self.assertEqual(live.printed, 0)  # the first line never reached out: nothing counts as printed

        live._emit(quiet=False)  # retry: both events print once each
        self.assertEqual(live.printed, 2)
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("build-a", lines[0])
        self.assertIn("build-b", lines[1])


class AdmitStatusLine(unittest.TestCase):
    def test_refused_last_dispatch_still_prints_batch_status_line(self):
        """A limit refusal of the batch's last dispatch still prints the batch status line, as an admitted one does."""
        a = SimpleNamespace(max_budget_usd=None, max_dispatches=1, max_sessions=100)
        c = SimpleNamespace(cost=0.0, disp=1, sessions=0, limit=None)
        dispatch = {"agent": "dev", "model": "sonnet"}
        batch = {"dispatches": [dispatch]}
        out = io.StringIO()
        with mock.patch.object(cli_wave.progress, "status_line", return_value="BATCH-STATUS"), contextlib.redirect_stdout(out):
            hit = cli_wave.admit_start(a, c, batch)(dispatch)
        self.assertTrue((hit or "").startswith("limit:"))
        self.assertIn("BATCH-STATUS", out.getvalue())


if __name__ == "__main__":
    unittest.main()
