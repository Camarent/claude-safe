"""Behaviour pins on the cli_wave helpers (task states, phase labels, ask-text parsing) on small fixtures."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import cli_wave_ask, cli_wave_status
from tests.support.tmpdirs import tracked_mkdtemp


class BehaviourPins(unittest.TestCase):
    def test_task_states_done_by_skip_and_merge_retry(self):
        evs = [
            {"ev": "skip", "task": "build-a"},
            {"ev": "dispatch", "task": "merge-w1"},
            {"ev": "skip", "task": "merge-w1-2"},
        ]
        self.assertEqual(
            cli_wave_status.task_states(evs),
            {"build-a": "done", "merge-w1": "done", "merge-w1-2": "done"},
        )

    def test_phase_label_three_states(self):
        self.assertEqual(cli_wave_status.phase_label({"dir": "02-build"}, True), "planned")
        self.assertEqual(cli_wave_status.phase_label({"dir": "02-build"}, False), "not planned yet")
        self.assertEqual(
            cli_wave_status.phase_label({"dir": "05-finish"}, False),
            "closing phase (tests, audits, merge, push, cleanup, retro)",
        )

    def test_ask_entries_counts_repeated_ask_with_paths_ignored(self):
        msg = "merge-w1: FAIL but no conflict in `a.md`\nmerge-w1: FAIL but no conflict in `b.md`\n"
        self.assertEqual(
            cli_wave_ask.ask_entries(msg),
            [("merge-w1", "FAIL but no conflict in `a.md`", "merge-w1: FAIL but no conflict in `a.md`", 2)],
        )

    def test_escape_nonprintable_escapes_format_and_control_keeps_tab(self):
        self.assertEqual(cli_wave_ask.escape_nonprintable("a\tb\u200bc\x01"), "a\tb\\u200Bc\\u0001")

    def test_ask_tail_without_report_path(self):
        self.assertEqual(cli_wave_ask.ask_tail("step: cause"), "error tail: none, the ask names no report file")

    def test_ask_tail_last_lines_of_named_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "r.md")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("".join(f"l{i}\n" for i in range(1, 8)))
            got = cli_wave_ask.ask_tail(f"step: cause see {path}")
        self.assertEqual(got, f"error tail, {path}:\n" + "\n".join(f"    l{i}" for i in range(3, 8)))


class FeatureStatusTasks(unittest.TestCase):
    """`feature_status` lists the tasks of a phase for both plan forms, and steps outside the tasks apart from them."""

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
            found = cli_wave_status.feature_status(SimpleNamespace(dir=d, stage="F", feature=None))
        self.assertTrue(found)
        return out.getvalue()

    def test_graph_depends_plan_without_wave_line_lists_its_tasks(self):
        text = "Graph: depends\n\n- task-1 first\n- task-2 second\n  Depends: task-1\n"
        out = self.feature_out(text, [{"ev": "skip", "task": "task-1"}])
        self.assertIn("overview: 1/2 planned tasks done, 1 left", out)
        self.assertIn("tasks (2 tasks): task-1 done, task-2 todo", out)

    def test_old_wave_plan_lists_tasks_and_counts_merge_steps_apart(self):
        text = "- task-1 first\n- task-2 second\n\n## Graph\nwave 1: task-1 | wave 2: task-2\n"
        events = [
            {"ev": "skip", "task": "task-1"},
            {"ev": "dispatch", "task": "merge-w1", "id": "m", "role": "merge"},
            {"ev": "report", "task": "merge-w1", "id": "m", "role": "merge", "verdict": "DONE"},
        ]
        out = self.feature_out(text, events)
        self.assertIn("overview: 1/2 planned tasks done, 1 left", out)
        self.assertIn("tasks (2 tasks): task-1 done, task-2 todo", out)
        self.assertIn("   merge-w1 done", out)
        self.assertNotIn("merge-w1 todo", out)


if __name__ == "__main__":
    unittest.main()
