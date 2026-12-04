"""Split of pipeline/cli_wave.py: every name of the old module still importable from it, each moved name is the same object in its new module, the touched modules stay under 500 lines, and the moved helpers keep their behaviour on fixtures."""

import importlib
import os
import sys
import tempfile
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import cli_wave

PKG = os.path.join(TOOLS, "pipeline")

# Every name the module had before the split (defined or used through cli_wave by tests and other modules).
NAMES_BEFORE_SPLIT = [
    "is_heavy",
    "order_by_model",
    "STUB_VERDICT",
    "CLEANUP_STEP",
    "_dry_copy",
    "_stub_plan",
    "_dry_answer",
    "_dry_env",
    "dry_walk",
    "_dry_loop",
    "_stale_reruns",
    "_kill_stale_sessions",
    "recover_unreported",
    "_HELD",
    "_flock_ex",
    "_take_lock",
    "_release_lock",
    "cmd_run",
    "_checkout_lock",
    "_staged_paths",
    "_squash_job",
    "reset_squash_residue",
    "_plan_only",
    "_run_locked",
    "_cleanup_done",
    "_closed_by_merged_pr",
    "_warn_open_gaps",
    "_run_guards",
    "_run_preflights",
    "_env_preflight",
    "_limit_hit",
    "_dispatch_limit_msg",
    "_session_limit_msg",
    "_LiveEvents",
    "_run_wave",
    "ASK_STEP_RE",
    "ASK_PATH_RE",
    "ASK_CMD_RE",
    "ASK_TAIL_LINES",
    "ASK_REVIEW_MARK",
    "ASK_FINDINGS_LINES",
    "ASK_ESCAPE_CATEGORIES",
    "_ask_entries",
    "_escape_nonprintable",
    "_ask_tail",
    "_retry_role",
    "_ask_text",
    "_blocked",
    "run_loop",
    "_task_state",
    "_task_states",
    "_MERGE_STEP",
    "_print_planning",
    "_feature_overview",
    "_task_waves",
    "_feature_status",
    "_phase_row",
    "_phase_label",
    "_print_phase_rows",
    "_wave_status",
    "_pause",
    "_follow_status",
    "cmd_status",
    "cmd_metrics",
    "_run_entry",
    "main",
    "other_driver",
    "FOLLOW_IDLE_POLLS",
    "EXIT_BLOCKED",
    "driver",
    "entry",
    "metrics",
    "pr_ops",
    "env_preflight",
    "ops_preflight",
    "lead_context",
    "argparse",
    "os",
]

# Moved name -> the module that owns it now. cli_wave re-exports each one.
OWNERS = {
    "cli_wave_status": [
        "_MERGE_STEP",
        "_task_state",
        "_task_states",
        "_print_planning",
        "_feature_overview",
        "_task_waves",
        "_feature_status",
        "_phase_row",
        "_phase_label",
        "_print_phase_rows",
        "_wave_status",
        "_pause",
        "_follow_status",
        "cmd_status",
        "cmd_metrics",
    ],
    "cli_wave_dry": ["STUB_VERDICT", "CLEANUP_STEP", "_dry_copy", "_stub_plan", "_dry_answer", "_dry_env", "dry_walk", "_dry_loop"],
    "cli_wave_lock": ["_HELD", "_flock_ex", "_take_lock", "_release_lock", "_checkout_lock"],
    "cli_wave_ask": [
        "ASK_STEP_RE",
        "ASK_PATH_RE",
        "ASK_CMD_RE",
        "ASK_TAIL_LINES",
        "ASK_REVIEW_MARK",
        "ASK_FINDINGS_LINES",
        "ASK_ESCAPE_CATEGORIES",
        "_ask_entries",
        "_escape_nonprintable",
        "_ask_tail",
        "_retry_role",
        "_ask_text",
    ],
}

TOUCHED = ["cli_wave.py"] + [f"{mod}.py" for mod in OWNERS]


def _line_count(path):
    with open(path, encoding="utf-8") as fh:
        return sum(1 for _ in fh)


class ReExportTest(unittest.TestCase):
    def test_every_old_name_importable_from_cli_wave(self):
        missing = [n for n in NAMES_BEFORE_SPLIT if not hasattr(cli_wave, n)]
        self.assertEqual(missing, [])

    def test_each_moved_name_is_the_same_object_in_its_new_module(self):
        for mod, names in OWNERS.items():
            path = os.path.join(PKG, f"{mod}.py")
            self.assertTrue(os.path.isfile(path), f"{mod}.py does not exist")
            owner = importlib.import_module(f"pipeline.{mod}")
            for name in names:
                with self.subTest(name=name):
                    self.assertIs(getattr(cli_wave, name), getattr(owner, name))


class SizeTest(unittest.TestCase):
    def test_touched_modules_under_500_lines(self):
        for rel in TOUCHED:
            path = os.path.join(PKG, rel)
            with self.subTest(module=rel):
                self.assertTrue(os.path.isfile(path), f"{rel} does not exist")
                self.assertLess(_line_count(path), 500)


class BehaviourPins(unittest.TestCase):
    def test_task_states_done_by_skip_and_merge_retry(self):
        evs = [
            {"ev": "skip", "task": "build-a"},
            {"ev": "dispatch", "task": "merge-w1"},
            {"ev": "skip", "task": "merge-w1-2"},
        ]
        self.assertEqual(
            cli_wave._task_states(evs),
            {"build-a": "done", "merge-w1": "done", "merge-w1-2": "done"},
        )

    def test_task_waves_reads_the_wave_graph_line(self):
        text = "# Tasks\n\nwave 1: build-a, build-b | wave 2: build-c\n"
        self.assertEqual(cli_wave._task_waves(text), [("wave 1", ["build-a", "build-b"]), ("wave 2", ["build-c"])])

    def test_task_waves_without_graph_line_is_empty(self):
        self.assertEqual(cli_wave._task_waves("# Tasks\n"), [])

    def test_phase_label_three_states(self):
        self.assertEqual(cli_wave._phase_label({"dir": "02-build"}, True), "planned")
        self.assertEqual(cli_wave._phase_label({"dir": "02-build"}, False), "not planned yet")
        self.assertEqual(
            cli_wave._phase_label({"dir": "05-finish"}, False),
            "closing phase (tests, audits, merge, push, cleanup, retro)",
        )

    def test_ask_entries_counts_repeated_ask_with_paths_ignored(self):
        msg = "merge-w1: FAIL but no conflict in `a.md`\nmerge-w1: FAIL but no conflict in `b.md`\n"
        self.assertEqual(
            cli_wave._ask_entries(msg),
            [("merge-w1", "FAIL but no conflict in `a.md`", "merge-w1: FAIL but no conflict in `a.md`", 2)],
        )

    def test_escape_nonprintable_escapes_format_and_control_keeps_tab(self):
        self.assertEqual(cli_wave._escape_nonprintable("a\tb\u200bc\x01"), "a\tb\\u200Bc\\u0001")

    def test_ask_tail_without_report_path(self):
        self.assertEqual(cli_wave._ask_tail("step: cause"), "error tail: none, the ask names no report file")

    def test_ask_tail_last_lines_of_named_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "r.md")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("".join(f"l{i}\n" for i in range(1, 8)))
            got = cli_wave._ask_tail(f"step: cause see {path}")
        self.assertEqual(got, f"error tail, {path}:\n" + "\n".join(f"    l{i}" for i in range(3, 8)))


if __name__ == "__main__":
    unittest.main()
