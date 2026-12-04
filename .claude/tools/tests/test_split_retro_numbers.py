"""Split pins for retro_numbers: every name it had is still importable from it, the wave and gate-line groups live in their own modules and are re-exported, the helpers keep their outputs on fixtures, and no module reaches 500 lines."""

import os
import sys
import tempfile
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from retro import retro_gate_lines, retro_waves
from retro import retro_numbers as rn

KEPT_NAMES = (
    "LEAD_CTX",
    "AGENT_CTX",
    "TURN_CAPS",
    "HEAVY",
    "HEAVY_SHARE",
    "TASK_MULT",
    "BIG_READS",
    "WAVE_MULT",
    "WAVE_MIN",
    "WAVE_FLOOR_USD",
    "NOTOOLS_SHARE",
    "CENT",
    "CTX_SLOW_S",
    "CTX_RECALL_MIN",
    "CTX_RECALL_MIN_FILES",
    "epoch",
    "explore_signals",
    "role_ratios",
    "explore_ratio",
    "stage_start",
    "_lead_signals",
    "_agent_signals",
    "_cost_shape_signals",
    "_before",
    "_with_session",
    "_add_lead",
    "analyse",
    "COLLAPSED_SIGNALS",
    "collapse",
    "render",
    "_json_lines",
    "_session_records",
    "_wave_tools",
    "wave_breakdown",
    "_no_tool_data",
    "_wave_costs",
    "_wave_cost_signals",
    "metrics_signals",
    "_context_event_signals",
    "_context_recall_signals",
    "context_signals",
    "_script_ids",
    "_report_index",
    "prec",
    "recall_lines",
    "_phase_size_summary",
    "phase_size_lines",
    "resolved_lines",
    "_gate_outcome",
    "prereview_lines",
    "BLOCK_CLASSES",
    "block_class",
    "blocked_lines",
    "_count_review_round",
    "_rounds_distribution",
    "review_round_lines",
    "_has",
    "_gate_consequence",
    "_gate_rows",
    "_veto_part",
    "_go_part",
    "_gate_summary",
    "gate_lines",
    "_stage_zero",
    "_stage_lead_lines",
    "digest_check",
    "_stage_window",
    "_read_metrics",
    "_stage_of",
    "lead_rows",
    "_new_unmatched",
    "lead_agent_events",
    "_sessions_by_stage",
    "main",
)

WAVE_NAMES = (
    "_json_lines",
    "_session_records",
    "_wave_tools",
    "wave_breakdown",
    "_no_tool_data",
    "_wave_costs",
    "_wave_cost_signals",
    "metrics_signals",
)

GATE_LINE_NAMES = (
    "_script_ids",
    "_report_index",
    "prec",
    "recall_lines",
    "_phase_size_summary",
    "phase_size_lines",
    "resolved_lines",
    "_gate_outcome",
    "prereview_lines",
    "BLOCK_CLASSES",
    "block_class",
    "blocked_lines",
    "_count_review_round",
    "_rounds_distribution",
    "review_round_lines",
    "_has",
    "_gate_consequence",
    "_gate_rows",
    "_veto_part",
    "_go_part",
    "_gate_summary",
    "gate_lines",
)

MODULE_LIMIT = 500


def _module_file(module):
    return os.path.join(TOOLS, "retro", module.__name__.split(".")[-1] + ".py")


class RetroNumbersSplitTest(unittest.TestCase):
    def test_retro_numbers_keeps_every_name(self):
        for name in KEPT_NAMES:
            with self.subTest(name=name):
                self.assertTrue(hasattr(rn, name), f"retro_numbers lost {name}")

    def test_moved_names_are_reexported_unchanged(self):
        for name in WAVE_NAMES:
            with self.subTest(name=name):
                self.assertIs(getattr(rn, name), getattr(retro_waves, name))
        for name in GATE_LINE_NAMES:
            with self.subTest(name=name):
                self.assertIs(getattr(rn, name), getattr(retro_gate_lines, name))

    def test_group_modules_define_their_moved_names(self):
        for name in WAVE_NAMES:
            with self.subTest(name=name):
                self.assertIn(name, vars(retro_waves))
        for name in GATE_LINE_NAMES:
            with self.subTest(name=name):
                self.assertIn(name, vars(retro_gate_lines))

    def test_modules_stay_under_limit(self):
        for module in (rn, retro_waves, retro_gate_lines):
            with self.subTest(module=module.__name__), open(_module_file(module), encoding="utf-8") as fh:
                self.assertLess(len(fh.read().splitlines()), MODULE_LIMIT)


class RetroNumbersOutputPinTest(unittest.TestCase):
    def test_role_ratios_formats_nav_share_and_skips_roles_without_search(self):
        rows = [
            ("dev", "t1", {"nav": 2, "grep": 10}),
            ("lead", "t1", {"nav": 0, "grep": 0}),
        ]
        self.assertEqual(rn.role_ratios(rows), "dev 2/12 (17%)")

    def test_role_ratios_none_when_no_search(self):
        self.assertEqual(rn.role_ratios([]), "none")

    def test_block_class_maps_reason_words(self):
        cases = {
            "Permission denied by sandbox": "permission",
            "precondition: task-3 not merged": "precondition",
            "file missing": "precondition",
            "parser logic bug": "defect",
            "": "defect",
            None: "defect",
        }
        for reason, want in cases.items():
            with self.subTest(reason=reason):
                self.assertEqual(rn.block_class(reason), want)

    def test_rounds_distribution_counts_first_second_and_later_rounds(self):
        self.assertEqual(rn._rounds_distribution([1, 1, 2, 3, 4]), "1: 2, 2: 1, 3+: 2")

    def test_rounds_distribution_zero_when_empty(self):
        self.assertEqual(rn._rounds_distribution([]), "1: 0, 2: 0, 3+: 0")

    def test_gate_summary_counts_vetoes_and_go_on_clauses(self):
        # (id, task, veto, skipped, consequence, first answer line)
        rows = [
            (1, "t1", True, False, "retry", ""),
            (2, "t2", True, False, "retry+pass", ""),
            (3, "t3", False, False, "fixed", ""),
            (4, "t4", False, True, "open", ""),
            (5, "t5", False, False, "notfixed", ""),
        ]
        self.assertEqual(
            rn._gate_summary(rows),
            "gate (local judge before Sonnet): 5 calls; vetoes 2 (lead retry 1, retry then PASS 1, skip 0+0, open 0); "
            "go-on 2 (Sonnet fixed 1, Sonnet did not fix 1, open 0); no answer 1",
        )

    def test_json_lines_keeps_only_object_lines_in_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "orch.jsonl")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write('{"a": 1}\nnot json\n[1, 2]\n{"b": 2}\n')
            self.assertEqual(rn._json_lines(path), [{"a": 1}, {"b": 2}])


if __name__ == "__main__":
    unittest.main()
