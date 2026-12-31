"""A fix plan fixes the class of a fault: the brief asks for the class and its other sites, and the start check reads both back per fix task."""

import argparse
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_fix_plan, plan_start_gate

HEAD = "# task-2: L7: read the setting in both scripts\nOrigin: fix-plan\nAudit-fix: yes\n"
CLASS = "Fault-class: an entry script starts without the project setting\n"
BODY = "\nPredicted paths: tools/a.py, tools/b.py\n\nTest: x\nDone: tools/a.py and tools/b.py read the setting\n"


class FixClassTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        env = mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1", "ORCH_NO_INDEX": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.stage = Path(self.root, ".work", "f")
        self.stage.mkdir(parents=True)
        Path(self.root, "pipeline.json").write_text(json.dumps({"fix_class_check": True}), encoding="utf-8")  # off by default
        (self.stage / "TASKS.md").write_text("# f\n\n## Tasks\n- task-1 L7: first - review: task\n- task-2 L7: fix - review: task\n", encoding="utf-8")
        (self.stage / "task-1.md").write_text("# task-1: L7: first\n\nTest: x\nDone: y\n", encoding="utf-8")

    def problems(self, text, known=("task-1",), asked=True):
        (self.stage / "task-2.md").write_text(text, encoding="utf-8")
        evs = [{"ev": "dispatch", "id": "a1", "task": "fix-plan-1", "known": list(known), "class_asked": asked}]
        return plan_start_gate.fix_round_problems(str(self.stage), evs, "fix-plan-1")

    def test_the_brief_asks_for_the_class_and_its_other_sites(self):
        a = argparse.Namespace(dir=self.root, stage="f")
        prompt = audit_fix_plan.fix_step(a, [], "fix-plan-1", [], "the audits found items.", "fix-plan-1", "why")["prompt"]
        self.assertIn("Fault-class:", prompt)
        self.assertIn("Other-sites:", prompt)

    def test_a_fix_task_that_covers_each_site_passes(self):
        self.assertEqual(self.problems(HEAD + CLASS + "Other-sites: tools/a.py main; tools/b.py main\n" + BODY), [])

    def test_a_site_the_task_leaves_out_is_a_problem(self):
        probs = self.problems(HEAD + CLASS + "Other-sites: tools/b.py main; tools/c.py main\n" + BODY)
        self.assertEqual(len(probs), 1, probs)
        self.assertIn("tools/c.py main", probs[0])

    def test_missing_headers_are_two_problems(self):
        self.assertEqual(len(self.problems(HEAD + BODY)), 2)

    def test_none_needs_the_search_that_found_no_other_site(self):
        self.assertEqual(len(self.problems(HEAD + CLASS + "Other-sites: none\n" + BODY)), 1)
        self.assertEqual(self.problems(HEAD + CLASS + "Other-sites: none - grep read_setting over tools\n" + BODY), [])

    def test_only_tasks_of_a_fix_round_are_checked(self):
        self.assertEqual(self.problems(HEAD + BODY, known=("task-1", "task-2")), [])
        self.assertEqual(self.problems(HEAD + BODY, asked=False), [])

    def test_a_task_file_the_cleanup_deleted_is_no_problem(self):
        self.assertEqual(self.problems(""), [])

    def test_the_check_and_the_clause_are_off_by_default(self):
        Path(self.root, "pipeline.json").write_text("{}", encoding="utf-8")
        self.assertEqual(self.problems(HEAD + BODY), [])
        a = argparse.Namespace(dir=self.root, stage="f")
        self.assertNotIn("Fault-class:", audit_fix_plan.fix_step(a, [], "fix-plan-1", [], "x", "k", "why")["prompt"])


if __name__ == "__main__":
    unittest.main()
