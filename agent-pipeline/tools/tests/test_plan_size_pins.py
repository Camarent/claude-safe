"""plan_rules_gates.check_task_size: a test file that pins a data file the task edits does not count toward TASK_FILES_FAIL."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_rules_gates
from pipeline.configuration.planning import TASK_FILES_FAIL
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"  # one task id for every case; asserts use TID, not a literal
DATA = "pipeline.json"  # the data file the task edits; tests/test_config.py pins it
PINNER = "tests/test_config.py"


class PinTestsNotSized(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.d = tracked_mkdtemp()
        git(self.repo, "init", "-q", "-b", "main")
        self.put(DATA, "{}\n")
        self.put(PINNER, f"DATA = '{DATA}'\n")

    def put(self, rel, text):
        p = Path(self.repo, rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        git(self.repo, "add", rel)

    def check(self, predicted):
        text = f"Predicted paths: {', '.join(predicted)}\n"
        Path(self.d, TID + ".md").write_text(text, encoding="utf-8")
        return plan_rules_gates.check_task_size(self.d, TID, self.repo)

    def code_files(self, count):
        return [f"src/f{i}.py" for i in range(count)]

    def test_eight_non_pin_paths_plus_the_pin_test_pass(self):
        # 8 files (the data file and 7 code files) plus the pinning test: the test is not counted.
        self.assertEqual(self.check([DATA, *self.code_files(TASK_FILES_FAIL - 1), PINNER]), [])

    def test_nine_non_pin_paths_plus_the_pin_test_still_fail(self):
        # decoy: 9 files besides the pinning test is over the cap, the exemption does not hide them.
        out = self.check([DATA, *self.code_files(TASK_FILES_FAIL), PINNER])
        self.assertEqual(len(out), 1)
        self.assertIn(f"{TASK_FILES_FAIL + 1} predicted files", out[0])

    def test_without_repo_pin_exemption_is_off(self):
        # no repo: the pinning test is counted (9 files, over the cap); with repo the same task is exempt.
        predicted = [DATA, *self.code_files(TASK_FILES_FAIL - 1), PINNER]
        Path(self.d, TID + ".md").write_text(f"Predicted paths: {', '.join(predicted)}\n", encoding="utf-8")
        out = plan_rules_gates.check_task_size(self.d, TID)
        self.assertEqual(len(out), 1)
        self.assertIn(f"{TASK_FILES_FAIL + 1} predicted files", out[0])
        self.assertEqual(self.check(predicted), [])
