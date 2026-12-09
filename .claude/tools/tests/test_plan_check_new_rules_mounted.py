"""plan_check.check_stage reaches the five plan-check rules added by the pipeline-hardening stage: each task holding one defect gives its error line in the stage result."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check
from tests.support.tmpdirs import tracked_mkdtemp

OLD = "src/old_widget.py"
OPS_DOC = "docs/ops-notes.md"


class NewRulesMountedTest(unittest.TestCase):
    def setUp(self):
        self.root = tracked_mkdtemp()
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)
        Path(self.root, "pipeline.json").write_text(json.dumps({"docs_dir": "docs"}), encoding="utf-8")
        Path(self.root, "docs").mkdir()
        Path(self.root, "docs", "guide.md").write_text(f"The widget lives in {OLD} for now.\n", encoding="utf-8")
        Path(self.root, OPS_DOC).write_text("# notes\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)

    def write(self, name, text):
        Path(self.d, name).write_text(text, encoding="utf-8")

    def stage(self, tasks):
        """tasks: {task id: task file text}; -> the check_stage problem lines."""
        self.write("TASKS.md", "## Tasks\n" + "".join(f"- [ ] {t} stage - owner: haiku - review: wave W1, haiku\n" for t in tasks))
        for t, text in tasks.items():
            self.write(f"{t}.md", f"# {t}\n{text}")
        return plan_check.check_stage(self.d, repo=self.root)[1]

    def test_each_new_rule_reports_its_defect_through_check_stage(self):
        probs = self.stage(
            {
                "task-1": f"Predicted paths: {OLD}\nGoal: delete `{OLD}`.\n",
                "task-2": "Predicted paths: src/b.py\nTest: grep -E 'foo[0-9]+' src/b.py\n",
                "task-3": f"Predicted paths: {OPS_DOC}\nGoal: write the observed retry timing into {OPS_DOC}\n",
                "task-4": "Predicted paths: src/d.py\nDone: C1: do not edit src/d.py; the change lives elsewhere\n",
                "task-5": "Type: code\nDone: C1: npm view left-pad version prints 1.3.0\n",
            }
        )
        self.assertTrue(any(p.startswith("docs-link:") and "task-1:" in p for p in probs), probs)
        self.assertTrue(any(p.startswith("test-line:") and "task-2:" in p for p in probs), probs)
        self.assertTrue(any("ops-N" in p and "task-3:" in p for p in probs), probs)
        self.assertTrue(any(p.startswith("forbidden-paths:") and "task-4:" in p for p in probs), probs)
        self.assertTrue(any(p.startswith("network-need:") and "task-5:" in p for p in probs), probs)


if __name__ == "__main__":
    unittest.main()
