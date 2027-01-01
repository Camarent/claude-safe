"""plan_check_stage.check_stage and check_feature reach the plan-check rules mounted by the later-clear-8 stage: each fault of each kind gives its line, and the kind's level comes from plan_problem.KIND_LEVELS."""

import argparse
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_feature, plan_check_stage
from pipeline.configuration.planning import AGENT_CAP_TEST, AGENT_PROMPTS_DIR, FOREIGN_REPO_TEST
from pipeline.plan_files import PHASE_HEAD
from pipeline.plan_problem import WARN, Problem
from tests.support.tmpdirs import tracked_mkdtemp

OLD = "src/old.py"
SHARED = "src/shared.py"
WIDGET_TEST = "tests/test_widget.py"
NEW_TEST = "tests/test_new_thing.py"
NEW_PROMPT = AGENT_PROMPTS_DIR + "new_agent.md"


def stage_tasks(waves):
    """-> TASKS.md text listing each task id of WAVES ({id: depth}); a task of depth 2 depends on every task of depth 1."""
    first = ",".join(t for t, depth in waves.items() if depth == 1)
    rows = "".join(f"- [ ] {t} stage - owner: haiku - review: task{f' - depends: {first}' if depth > 1 else ''}\n" for t, depth in waves.items())
    return f"Graph: depends\n\n## Tasks\n{rows}\n## Graph\n"


class MountedChecksTest(unittest.TestCase):
    def setUp(self):
        self.root = tracked_mkdtemp()
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)
        Path(self.root, "pipeline.local.json").write_text(json.dumps({"gates": [{"name": "check", "cmd": "scripts/dev.sh check"}]}), encoding="utf-8")
        for rel, text in (
            (SHARED, "x = 1\n"),
            (OLD, "y = 2\n"),
            (WIDGET_TEST, f"from {OLD[:-3].replace('/', '.')} import y  # {OLD}\n"),
            (FOREIGN_REPO_TEST, ""),
            (AGENT_CAP_TEST, ""),
        ):
            Path(self.root, rel).parent.mkdir(parents=True, exist_ok=True)
            Path(self.root, rel).write_text(text, encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)

    def write(self, name, text, folder=None):
        Path(folder or self.d, name).write_text(text, encoding="utf-8")

    def stage_problems(self, waves, tasks):
        """waves: {task id: wave}; tasks: {task id: task file text} -> the check_stage problem lines."""
        self.write("TASKS.md", stage_tasks(waves))
        for t, text in tasks.items():
            self.write(f"{t}.md", f"# {t}\n{text}")
        return plan_check_stage.check_stage(self.d, repo=self.root)[1]

    def test_check_stage_reports_each_stage_fault(self):
        probs = self.stage_problems(
            {"task-1": 1, "task-2": 1, "task-3": 1, "task-4": 2, "task-5": 1, "task-6": 1, "task-7": 1, "task-8": 2},
            {
                "task-1": f"Predicted paths: {SHARED}\nGoal: add a helper.\nTest: cs-qrun -- pytest tests/test_widget.py\n",
                "task-2": f"Predicted paths: src/two.py\nGoal: edit {SHARED} to log.\nTest: cs-qrun -- pytest tests/test_widget.py\n",
                "task-3": f"Predicted paths: {OLD}\nGoal: delete `{OLD}`.\nTest: cs-qrun -- pytest tests/test_widget.py\n",
                "task-4": f"Predicted paths: {WIDGET_TEST}\nGoal: update {WIDGET_TEST}.\nTest: cs-qrun -- pytest {WIDGET_TEST}\n",
                "task-5": 'Predicted paths: src/five.py\nGoal: write five.\nTest: echo "unterminated\n',
                "task-6": f"Predicted paths: {NEW_TEST}\nGoal: add the test.\nDone: C1: {NEW_TEST} reads pipeline.json\nTest: cs-qrun -- pytest {NEW_TEST}\n",
                "task-7": f"Predicted paths: {NEW_PROMPT}\nGoal: add the agent prompt.\nTest: cs-qrun -- pytest {WIDGET_TEST}\n",
                "task-8": f"Predicted paths: {WIDGET_TEST}\nGoal: delete `{WIDGET_TEST}`.\nTest: test ! -e {WIDGET_TEST}\n",
            },
        )
        self.assertTrue(any(p.startswith("delete-split:") and "task-3" in p and "task-4" in p for p in probs), probs)
        self.assertTrue(any(p.startswith("delete-test: task-8") and "task-4" in p for p in probs), probs)
        self.assertTrue(any(p.startswith("shell-syntax:") and "task-5" in p for p in probs), probs)
        bare = [p for p in probs if p.startswith("bare-copy:") and "task-6" in p]
        self.assertEqual(len(bare), 1, probs)
        self.assertEqual(Problem.parse(bare[0]).level, WARN)
        cap = [p for p in probs if p.startswith("agent-cap:") and "task-7" in p]
        self.assertEqual(len(cap), 1, probs)
        self.assertEqual(Problem.parse(cap[0]).level, WARN)
        self.assertFalse([p for p in probs if p.startswith("wave-share:")], probs)


class MountedFeatureTest(unittest.TestCase):
    def setUp(self):
        self.root = tracked_mkdtemp()
        Path(self.root, "pipeline.local.json").write_text(json.dumps({"gates": [{"name": "check", "cmd": "scripts/dev.sh check"}]}), encoding="utf-8")
        self.fdir = os.path.join(self.root, ".work", "f")
        os.makedirs(self.fdir)

    def feature_problems(self, done_when, checklist_cmd):
        """-> the check_feature problem lines of a one-phase feature whose phase done_when and checklist cmd are given."""
        plan = (
            f"# Plan: f\n\n## Goal\ng\n\n## Acceptance checklist\n- cmd: {checklist_cmd}\n\n## Phases\n{PHASE_HEAD}"
            f"| 01-a | g | {done_when} |  | src/a | todo | 20 |\n"
        )
        Path(self.fdir, "Plan.md").write_text(plan, encoding="utf-8")
        a = argparse.Namespace(dir=self.root, feature="f")
        return plan_check_feature.check_feature(a, self.fdir)[1]

    def test_check_feature_full_gate_in_done_when_errors(self):
        probs = self.feature_problems("scripts/dev.sh check", "true")
        self.assertTrue(any(p.startswith("full-gate:") and "done_when" in p for p in probs), probs)

    def test_check_feature_full_gate_in_checklist_errors(self):
        probs = self.feature_problems("true", "scripts/dev.sh check")
        self.assertTrue(any(p.startswith("full-gate:") and "checklist" in p for p in probs), probs)

    def test_check_feature_shell_syntax_in_done_when_errors(self):
        probs = self.feature_problems('for f in ""; do echo "$f"; done', "true")
        self.assertTrue(any(p.startswith("shell-syntax:") and "done_when" in p for p in probs), probs)

    def test_check_feature_shell_syntax_in_checklist_errors(self):
        probs = self.feature_problems("true", 'for f in ""; do echo "$f"; done')
        self.assertTrue(any(p.startswith("shell-syntax:") and "checklist" in p for p in probs), probs)

    def test_check_feature_clean_done_when_and_checklist_add_no_gate_fault(self):
        probs = self.feature_problems("true", "true")
        self.assertFalse(any(p.startswith(("shell-syntax:", "full-gate:")) for p in probs), probs)


if __name__ == "__main__":
    unittest.main()
