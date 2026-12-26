"""plan_toolcmd: a task that changes a pipeline module a tool source runs through tool_cmd needs a test that runs it as a script."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check, plan_check_stage, plan_toolcmd

TID = "task-1"  # task id under test; a named constant keeps the asserts free of path-like literals
MOD = "pipeline/steps_docfix.py"  # a module a tool source runs through tool_cmd
DECOY = "pipeline/decoy.py"  # a module no tool source runs through tool_cmd
TOOL = "agent-pipeline/tools/pipeline/steps_docfix.py"  # the Predicted path that changes MOD
DECOY_PATH = "agent-pipeline/tools/pipeline/decoy.py"  # the Predicted path that changes DECOY
TEST_RUNS = "agent-pipeline/tools/tests/test_docfix_script.py"  # a test file that runs MOD as a script
TEST_PLAIN = "agent-pipeline/tools/tests/test_docfix_plain.py"  # a test file that imports MOD but never runs it as a script
PLANNED = "agent-pipeline/tools/tests/test_docfix_new.py"  # a test file the task creates: not in the tree yet
NAMED = frozenset({MOD})


class T(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.repo = td.name
        self.d = os.path.join(self.repo, ".work", "s")
        os.makedirs(self.d)

    def write(self, rel, text):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def task(self, *paths, test_line="", goal=""):
        self.write(os.path.join(".work", "s", TID + ".md"), f"Predicted paths: {', '.join(paths)}\n{goal}{test_line}\n")

    def check(self):
        return plan_toolcmd.check_toolcmd(self.d, TID, self.repo, named=NAMED)

    def test_changed_module_without_test_warns_and_names_it(self):
        self.task(TOOL)
        got = self.check()
        self.assertEqual(len(got), 1)
        self.assertIn(MOD, got[0])
        self.assertTrue(got[0].startswith(plan_toolcmd.TOOLCMD_PREFIX))
        self.assertEqual(plan_check.errors_of(got), [])

    def test_predicted_test_that_runs_the_module_passes(self):
        self.write(TEST_RUNS, f'run = tool_cmd("{MOD}")\n')
        self.task(TOOL, TEST_RUNS)
        self.assertEqual(self.check(), [])

    def test_predicted_test_that_only_imports_the_module_warns(self):
        self.write(TEST_PLAIN, "from pipeline import steps_docfix\n")
        self.task(TOOL, TEST_PLAIN)
        self.assertEqual(len(self.check()), 1)

    def test_path_mentioned_in_assert_message_does_not_count(self):
        self.write(TEST_PLAIN, f'assert True, "{MOD}"  # {MOD} is named here only\n')
        self.task(TOOL, TEST_PLAIN)
        self.assertEqual(len(self.check()), 1)

    def test_planned_test_file_the_goal_adds_counts(self):
        self.task(TOOL, PLANNED, goal=f"Goal: Add {PLANNED} that runs {MOD} as a script.\n")
        self.assertEqual(self.check(), [])

    def test_predicted_test_file_missing_and_not_added_warns(self):
        self.task(TOOL, PLANNED)
        self.assertEqual(len(self.check()), 1)

    def test_test_line_word_that_runs_the_module_passes(self):
        self.write(TEST_RUNS, f'run = tool_cmd("{MOD}")\n')
        self.task(TOOL, test_line="Test: scripts/dev.sh test test_docfix_script.py")
        self.assertEqual(self.check(), [])

    def test_decoy_module_not_named_by_tool_cmd_is_ignored(self):
        self.task(DECOY_PATH)
        self.assertEqual(self.check(), [])

    def test_task_without_tool_module_is_ignored(self):
        self.task("src/other.py")
        self.assertEqual(self.check(), [])

    def test_tool_cmd_modules_scans_sources_and_skips_test_folders(self):
        self.write("pipeline/caller.py", f'cmd = tool_cmd("{MOD}")\n')
        self.write("tests/t.py", f'cmd = tool_cmd("{DECOY}")\n')
        self.assertEqual(plan_toolcmd.tool_cmd_modules(self.repo), frozenset({MOD}))

    def test_wired_into_task_file_problems(self):
        # plan_check_stage._task_file_problems reports the toolcmd warning of its entry: a real call site (steps_docfix) with no test that runs it
        self.task(TOOL)
        e = {"id": TID, "wave": 2, "depends": []}
        got = plan_check_stage._task_file_problems(self.d, e, [e], self.repo, [], None, [])
        self.assertTrue(any(p.startswith(plan_toolcmd.TOOLCMD_PREFIX) and "steps_docfix.py" in p for p in got), got)


if __name__ == "__main__":
    unittest.main()
