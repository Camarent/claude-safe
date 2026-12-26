"""Behaviour pins on the cli_wave helpers (task states, phase labels, ask-text parsing) on small fixtures."""

import os
import sys
import tempfile
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import cli_wave_ask, cli_wave_status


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

    def test_task_waves_reads_the_wave_graph_line(self):
        text = "# Tasks\n\nwave 1: build-a, build-b | wave 2: build-c\n"
        self.assertEqual(cli_wave_status.task_waves(text), [("wave 1", ["build-a", "build-b"]), ("wave 2", ["build-c"])])

    def test_task_waves_without_graph_line_is_empty(self):
        self.assertEqual(cli_wave_status.task_waves("# Tasks\n"), [])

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


if __name__ == "__main__":
    unittest.main()
