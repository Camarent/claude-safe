"""plan_scan_tool.check_scan_tool: a task whose Goal, Test or Done line runs a scan tool (vulture, knip) gets one scan-tool error."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_scan_tool
from pipeline.configuration import SCAN_TOOL_PREFIX

TASK_ID = "task-1"


class ScanToolTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.d = td.name

    def check(self, text):
        with open(os.path.join(self.d, TASK_ID + ".md"), "w", encoding="utf-8") as f:
            f.write(text)
        return plan_scan_tool.check_scan_tool(self.d, TASK_ID)

    def test_test_and_done_lines_running_a_tool_error(self):
        for line in ("Test: npx vulture src --min-confidence 80", "Done: knip --production exits 0", "Goal: find dead code with vulture"):
            got = self.check(f"{line}\n")
            self.assertEqual(len(got), 1, line)
            self.assertTrue(got[0].startswith(SCAN_TOOL_PREFIX), got[0])
            self.assertIn(TASK_ID, got[0])

    def test_one_error_per_task_file(self):
        got = self.check("Test: vulture .\nDone: knip --production\n")
        self.assertEqual(len(got), 1)

    def test_tool_name_before_a_sentence_final_dot_or_comma_errors(self):
        for line in ("Done: run vulture.", "Done: knip, then stop"):
            got = self.check(f"{line}\n")
            self.assertEqual(len(got), 1, line)
            self.assertTrue(got[0].startswith(SCAN_TOOL_PREFIX), got[0])

    def test_script_name_after_the_tool_name_does_not_match(self):
        self.assertEqual(self.check("Done: vulture.py reports nothing\n"), [])

    def test_longer_word_containing_the_tool_name_does_not_match(self):
        self.assertEqual(self.check("Test: cs-qrun -- pytest vulturesque_test.py\nDone: knippers stay green\n"), [])

    def test_config_file_name_does_not_match(self):
        self.assertEqual(self.check("Done: knip.json keeps its entry key\n"), [])

    def test_hit_list_written_in_the_task_file_does_not_match(self):
        text = "Test: cs-qrun -- pytest test_x.py\nHit list: vulture reports unused_fn in old.py\nknip: 3 unused exports\n"
        self.assertEqual(self.check(text), [])

    def test_tool_name_outside_goal_test_done_does_not_match(self):
        self.assertEqual(self.check("Scope: do not run vulture here\nPredicted paths: a.py\n"), [])


if __name__ == "__main__":
    unittest.main()
