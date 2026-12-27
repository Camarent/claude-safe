"""plan_gap_keys: the class key of a GAP line, the plan-folder history, the repeat check and the gap checklist; pins the gap settings in configuration/planning.py."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_gap_keys
from pipeline.configuration import GAP_CHECKLIST_HEAD, GAP_CLASS_OTHER, GAP_CLASS_RULES, GAP_HISTORY_FILE
from tests.support.tmpdirs import tracked_mkdtemp

MISSING_GATE = "missing-gate"
UNCOVERED = "uncovered-item"
WRONG_PATH = "wrong-path"

# ui-gaps-3: three FAILs in a row, each with the same two gaps (owner task for the shared harness file, built shots)
UI_OWNER = "GAP: no task owns tests/harness.ts, the shared harness file; name one owner task for it"
UI_SHOTS = "GAP: the Done line has no gate that checks the built shots"

# later-clear-3 round 1: five gaps, rebuilt from the plan-last.md prose (the verbatim lines are not in the tree)
BACKLOG_ROUND_1 = [
    "GAP: no task runs the gates: task-7 is missing the check, ccn and cov run",
    "GAP: task-4 Predicted paths miss configuration/planning.py",
    "GAP: request item 9 has no owner task",
    "GAP: the Goal line disagrees with the task-6 Done line about item 4",
    "GAP: item 7 cites commit c3508950 with no test named",
]


class GapKeyTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()

    def test_each_gap_line_gets_one_class_key(self):
        self.assertEqual(plan_gap_keys.gap_key(UI_SHOTS), MISSING_GATE)
        self.assertEqual(plan_gap_keys.gap_key("GAP: request item 9 has no task"), UNCOVERED)
        self.assertEqual(plan_gap_keys.gap_key("GAP: task-4 Predicted paths miss a file"), WRONG_PATH)
        self.assertEqual(plan_gap_keys.gap_key("GAP: the Goal line reads badly"), GAP_CLASS_OTHER)

    def test_no_history_means_no_repeat_and_no_checklist(self):
        self.assertEqual(plan_gap_keys.consecutive_repeats(self.d), [])
        self.assertEqual(plan_gap_keys.gap_checklist(self.d), "")

    def test_a_clean_review_gives_an_empty_checklist(self):
        plan_gap_keys.record_gaps(self.d, [])
        self.assertEqual(plan_gap_keys.gap_checklist(self.d), "")

    def test_ui_gaps_3_three_fails_of_the_same_class_repeat(self):
        gaps = [UI_OWNER, UI_SHOTS]
        plan_gap_keys.record_gaps(self.d, gaps)
        self.assertEqual(plan_gap_keys.consecutive_repeats(self.d), [])
        plan_gap_keys.record_gaps(self.d, gaps)
        self.assertEqual(plan_gap_keys.consecutive_repeats(self.d), [MISSING_GATE, UNCOVERED])
        plan_gap_keys.record_gaps(self.d, gaps)
        self.assertEqual(plan_gap_keys.consecutive_repeats(self.d), [MISSING_GATE, UNCOVERED])
        checklist = plan_gap_keys.gap_checklist(self.d)
        self.assertTrue(checklist.startswith(GAP_CHECKLIST_HEAD + "\n"))
        self.assertIn(UI_OWNER, checklist)
        self.assertIn(UI_SHOTS, checklist)

    def test_backlog_clear_3_round_1_gaps_become_the_checklist(self):
        plan_gap_keys.record_gaps(self.d, BACKLOG_ROUND_1)
        checklist = plan_gap_keys.gap_checklist(self.d)
        for gap in BACKLOG_ROUND_1:
            self.assertIn(gap, checklist)
        round_2 = ["GAP: task-4 Predicted paths still miss configuration/planning.py"]
        plan_gap_keys.record_gaps(self.d, round_2)
        self.assertEqual(plan_gap_keys.consecutive_repeats(self.d), [WRONG_PATH])

    def test_two_gaps_of_different_classes_do_not_repeat(self):
        plan_gap_keys.record_gaps(self.d, [UI_SHOTS])
        plan_gap_keys.record_gaps(self.d, [UI_OWNER])
        self.assertEqual(plan_gap_keys.consecutive_repeats(self.d), [])

    def test_the_checklist_follows_the_last_recorded_review(self):
        plan_gap_keys.record_gaps(self.d, [UI_OWNER])
        plan_gap_keys.record_gaps(self.d, [UI_SHOTS])
        checklist = plan_gap_keys.gap_checklist(self.d)
        self.assertIn(UI_SHOTS, checklist)
        self.assertNotIn(UI_OWNER, checklist)
        self.assertTrue(os.path.isfile(os.path.join(self.d, GAP_HISTORY_FILE)))


class GapSettingsPinTest(unittest.TestCase):
    """Pins the gap settings of configuration/planning.py: the class keys and the history file name."""

    def test_class_rules_hold_the_four_class_keys_in_order(self):
        self.assertEqual([key for key, _ in GAP_CLASS_RULES], [MISSING_GATE, UNCOVERED, WRONG_PATH])
        self.assertEqual(GAP_CLASS_OTHER, "other")

    def test_history_file_name_is_pinned(self):
        self.assertEqual(GAP_HISTORY_FILE, "plan-gap-history.jsonl")


if __name__ == "__main__":
    unittest.main()
