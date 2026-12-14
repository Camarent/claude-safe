"""The plan review asks, on a ui stage, who supplies each new UI input in production."""

import os
import pathlib
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline import plan_review as pr

AGENT_FILE = pathlib.Path(__file__).resolve().parents[2] / "agents" / "plan-reviewer.md"


class UiInputCheckTest(unittest.TestCase):
    def test_ui_stage_brief_holds_the_check(self):
        text = pr.build_prompt(pr.KIND_TASK, "feat", "r.md", ui=True)
        self.assertIn(pr.UI_INPUT_CHECK, text)

    def test_non_ui_stage_brief_has_no_check(self):
        text = pr.build_prompt(pr.KIND_TASK, "feat", "r.md", ui=False)
        self.assertNotIn(pr.UI_INPUT_CHECK, text)
        self.assertNotIn("UI input", text)

    def test_default_stage_has_no_check(self):
        self.assertNotIn(pr.UI_INPUT_CHECK, pr.build_prompt(pr.KIND_SINGLE, "feat", "r.md"))

    def test_agent_file_carries_the_check(self):
        with open(AGENT_FILE, encoding="utf-8") as fh:
            agent = fh.read()
        self.assertIn("ui stage", agent)
        self.assertIn("UI input", agent)
        self.assertIn("supplies", agent)


if __name__ == "__main__":
    unittest.main()
