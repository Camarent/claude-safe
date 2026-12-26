"""plan_e2e.check_e2e, through plan_check_stage.check_stage: an end-to-end task (Predicted paths match `e2e_globs`) that says mock needs a reachable `Mock of:` consumer (`e2e-mock:`), and needs a reachable `e2e_harness` file (`e2e-harness:`). No setting, or a task that is not end-to-end: silent."""

import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_stage
from tests.support.tmpdirs import tracked_mkdtemp

E2E_GLOB = "tests/e2e/*"
HARNESS = "tests/e2e/harness.py"
MISSING_HARNESS = "tests/e2e/missing_harness.py"
CONSUMER = "src/consumer.py"
WIDGET_TEST = "tests/test_widget.py"
E2E_MOCK = "e2e-mock:"
E2E_HARNESS = "e2e-harness:"
FLOW_TASK = "task-2"
HARNESS_TASK = "task-1"
MISSING_CONSUMER = "src/new_consumer.py"


DEPENDS_RE = re.compile(r"^Depends: (\S+)$", re.MULTILINE)


def stage_tasks(tasks):
    """-> TASKS.md text of TASKS ({id: task file text}): a task whose `Depends:` line names a task sits in wave 2 with that dependency as its `- depends:`, the others in wave 1."""
    waves, rows = {}, []
    for t, text in tasks.items():
        dep = DEPENDS_RE.search(text)
        waves[t] = 2 if dep else 1
        rows.append(f"- [ ] {t} stage - owner: haiku - review: wave W{waves[t]}, haiku" + (f" - depends: {dep[1]}" if dep else "") + "\n")
    graph = " | ".join(f"wave {w}: " + ", ".join(t for t, x in waves.items() if x == w) for w in sorted(set(waves.values())))
    return "## Tasks\n" + "".join(rows) + f"\n## Graph\n{graph}\n"


def flow_task(extra_done="", goal="run the flow against a mock server", depends=HARNESS_TASK, predicted=None):
    """-> the text of the end-to-end task FLOW_TASK."""
    paths = predicted or "tests/e2e/test_flow.py"
    return f"Depends: {depends}\nPredicted paths: {paths}\nGoal: {goal}.\n{extra_done}Test: cs-qrun -- pytest {WIDGET_TEST}\n"


class E2eCheckTest(unittest.TestCase):
    def setUp(self):
        self.root = tracked_mkdtemp()
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)
        for rel in (CONSUMER, WIDGET_TEST, HARNESS):
            Path(self.root, rel).parent.mkdir(parents=True, exist_ok=True)
            Path(self.root, rel).write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)

    def stage_problems(self, cfg, tasks):
        """cfg: pipeline.json settings; tasks: {task id: task file text} -> the check_stage problem lines."""
        Path(self.root, "pipeline.json").write_text(json.dumps(cfg), encoding="utf-8")
        Path(self.d, "TASKS.md").write_text(stage_tasks(tasks), encoding="utf-8")
        for t, text in tasks.items():
            Path(self.d, f"{t}.md").write_text(f"# {t}\n{text}", encoding="utf-8")
        return plan_check_stage.check_stage(self.d, repo=self.root)[1]

    def e2e_problems(self, cfg, tasks):
        return [p for p in self.stage_problems(cfg, tasks) if p.startswith((E2E_MOCK, E2E_HARNESS))]

    def test_unset_settings_are_silent(self):
        tasks = {HARNESS_TASK: f"Predicted paths: {HARNESS}\nTest: cs-qrun -- pytest {WIDGET_TEST}\n", FLOW_TASK: flow_task()}
        self.assertEqual(self.e2e_problems({}, tasks), [])

    def test_end_to_end_mock_without_mock_of_warns(self):
        cfg = {"e2e_globs": [E2E_GLOB], "e2e_harness": [HARNESS]}
        tasks = {HARNESS_TASK: f"Predicted paths: {HARNESS}\nTest: cs-qrun -- pytest {WIDGET_TEST}\n", FLOW_TASK: flow_task()}
        probs = self.e2e_problems(cfg, tasks)
        self.assertEqual(
            [p for p in probs if p.startswith(E2E_MOCK)],
            [
                f"{E2E_MOCK} {FLOW_TASK}: end-to-end task says mock, stub or fake: add `Mock of: <path> <symbol>` naming the consumer, a path that exists or is predicted by it or a dependency"
            ],
            probs,
        )

    def test_mock_of_existing_consumer_is_silent(self):
        cfg = {"e2e_globs": [E2E_GLOB], "e2e_harness": [HARNESS]}
        tasks = {
            HARNESS_TASK: f"Predicted paths: {HARNESS}\nTest: cs-qrun -- pytest {WIDGET_TEST}\n",
            FLOW_TASK: flow_task(extra_done=f"Mock of: {CONSUMER} run_flow\n"),
        }
        self.assertEqual(self.e2e_problems(cfg, tasks), [])

    def test_mock_of_missing_consumer_warns(self):
        cfg = {"e2e_globs": [E2E_GLOB], "e2e_harness": [HARNESS]}
        tasks = {
            HARNESS_TASK: f"Predicted paths: {HARNESS}\nTest: cs-qrun -- pytest {WIDGET_TEST}\n",
            FLOW_TASK: flow_task(extra_done="Mock of: src/missing.py run_flow\n"),
        }
        probs = self.e2e_problems(cfg, tasks)
        self.assertTrue(any(p.startswith(E2E_MOCK) and FLOW_TASK in p for p in probs), probs)

    def test_harness_absent_from_tree_and_task_warns(self):
        cfg = {"e2e_globs": [E2E_GLOB], "e2e_harness": [MISSING_HARNESS]}
        tasks = {FLOW_TASK: flow_task(depends="", goal="run the flow end to end", predicted="tests/e2e/test_flow.py")}
        probs = self.e2e_problems(cfg, tasks)
        self.assertTrue(any(p.startswith(E2E_HARNESS) and FLOW_TASK in p for p in probs), probs)

    def test_harness_predicted_by_dependency_is_silent(self):
        """The harness is absent from the tree but a dependency predicts it: no warning."""
        cfg = {"e2e_globs": [E2E_GLOB], "e2e_harness": [MISSING_HARNESS]}
        tasks = {
            HARNESS_TASK: f"Predicted paths: {MISSING_HARNESS}\nTest: cs-qrun -- pytest {WIDGET_TEST}\n",
            FLOW_TASK: flow_task(extra_done=f"Mock of: {CONSUMER} run_flow\n"),
        }
        self.assertEqual(self.e2e_problems(cfg, tasks), [])

    def test_harness_predicted_by_task_itself_is_silent(self):
        """The harness is absent from the tree and the end-to-end task predicts it itself: no warning."""
        cfg = {"e2e_globs": [E2E_GLOB], "e2e_harness": [MISSING_HARNESS]}
        tasks = {FLOW_TASK: flow_task(depends="", predicted=f"tests/e2e/test_flow.py, {MISSING_HARNESS}", extra_done=f"Mock of: {CONSUMER} run_flow\n")}
        self.assertEqual(self.e2e_problems(cfg, tasks), [])

    def test_mock_of_consumer_predicted_by_dependency_is_silent(self):
        """The Mock of consumer is absent from the tree but a dependency predicts it: no warning."""
        cfg = {"e2e_globs": [E2E_GLOB], "e2e_harness": [HARNESS]}
        tasks = {
            HARNESS_TASK: f"Predicted paths: {HARNESS}, {MISSING_CONSUMER}\nTest: cs-qrun -- pytest {WIDGET_TEST}\n",
            FLOW_TASK: flow_task(extra_done=f"Mock of: {MISSING_CONSUMER} run_flow\n"),
        }
        self.assertEqual(self.e2e_problems(cfg, tasks), [])

    def test_backticked_mock_of_existing_consumer_is_silent(self):
        cfg = {"e2e_globs": [E2E_GLOB], "e2e_harness": [HARNESS]}
        tasks = {
            HARNESS_TASK: f"Predicted paths: {HARNESS}\nTest: cs-qrun -- pytest {WIDGET_TEST}\n",
            FLOW_TASK: flow_task(extra_done=f"Mock of: `{CONSUMER}` `run_flow`\n"),
        }
        self.assertEqual(self.e2e_problems(cfg, tasks), [])

    def test_non_end_to_end_task_with_mock_is_silent(self):
        cfg = {"e2e_globs": [E2E_GLOB], "e2e_harness": [MISSING_HARNESS]}
        tasks = {FLOW_TASK: f"Predicted paths: {CONSUMER}\nGoal: mock the consumer.\nTest: cs-qrun -- pytest {WIDGET_TEST}\n"}
        self.assertEqual(self.e2e_problems(cfg, tasks), [])


if __name__ == "__main__":
    unittest.main()
