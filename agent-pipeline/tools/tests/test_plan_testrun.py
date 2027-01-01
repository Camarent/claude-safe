"""plan.py testrun: judge table with a fake runner, and testrun_stage on a throwaway git repo (no real test suite runs)."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_dryrun, plan_testrun
from pipeline.configuration import GATE_TIMEOUT_S

TASK_1 = "task-1"
TASK_2 = "task-2"

# (name, exit code, output, rejected?)
CASES = [
    ("pass", 0, "1 passed", False),
    ("assertion failure", 1, "AssertionError: 2 != 3", False),
    ("import error", 1, "ImportError: cannot import name 'x'", False),
    ("module not found, not predicted: setup failure", 1, "ModuleNotFoundError: No module named 'y'", True),
    ("attribute error", 1, "AttributeError: module has no attribute 'z'", False),
    ("collection error of a new file", 2, "ERROR collecting tests/test_new.py", False),
    ("no match, exit 3", 3, "", True),
    ("no match, message", 5, "ERROR: no test files match the pattern", True),
    ("command not found, exit 127 (setup note, not a plan error)", 127, "sh: 1: pytestx: not found", False),
    ("not executable, exit 126", 126, "sh: 1: ./run: Permission denied", True),
    ("command not found message", 2, "sh: 1: pytestx: command not found", True),
    ("missing executable", 2, "sh: 1: pytest: No such file or directory", True),
]


class TimeoutMessage(unittest.TestCase):
    def test_message_names_the_runner_limit_not_the_gate_limit(self):
        # run_timed with a 1 s limit: the judge message must state 1 s, not GATE_TIMEOUT_S
        code, out = plan_dryrun.run_timed(os.getcwd(), "sleep 30", timeout_s=1)
        msg = plan_testrun.judge("task-x", "sleep 30", code, out)
        self.assertIn("(1 s)", msg)
        self.assertNotIn(str(GATE_TIMEOUT_S), msg)


class Judge(unittest.TestCase):
    def test_table(self):
        # the rejected rows must produce a problem: an always-accept judge fails here
        for name, code, out, rejected in CASES:
            with self.subTest(name):
                msg = plan_testrun.judge(f"{TASK_1}", "pytest -q", code, out)
                if rejected:
                    self.assertIn(f"{TASK_1}", msg)
                else:
                    self.assertEqual(msg, "")


class Stage(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-testrun-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)
        for a in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
            subprocess.run(["git", "-C", self.root, *a], check=True, capture_output=True)
        with open(os.path.join(self.root, "f.txt"), "w") as f:
            f.write("x\n")
        for a in (["add", "f.txt"], ["commit", "-qm", "c"]):
            subprocess.run(["git", "-C", self.root, *a], check=True, capture_output=True)
        with open(os.path.join(self.d, "TASKS.md"), "w") as f:
            f.write(
                f"## Tasks\n- [ ] {TASK_1} one - owner: haiku - review: task\n- [ ] {TASK_2} two - owner: haiku - review: task\n\n## Graph\nGraph: depends\n"
            )

    def task(self, tid, test, kind="code"):
        with open(os.path.join(self.d, tid + ".md"), "w") as f:
            f.write(f"Type: {kind}\nPredicted paths: f.txt\nTest: {test}\n")

    def fake(self, results):
        calls = []

        def run(wt, cmd, env):
            calls.append(cmd)
            # the worktree is a real checkout of HEAD: the file the repo has must be there
            self.assertTrue(os.path.exists(os.path.join(wt, "f.txt")))
            return results[cmd]

        return run, calls

    def test_rejects_no_match_and_keeps_accepted(self):
        self.task(f"{TASK_1}", "pytest -q tests/test_gone.py")
        self.task(f"{TASK_2}", "pytest -q tests/test_new.py")
        run, calls = self.fake({"pytest -q tests/test_gone.py": (3, ""), "pytest -q tests/test_new.py": (1, "AssertionError")})
        n, probs = plan_testrun.testrun_stage(self.d, self.root, runner=run)
        self.assertEqual(n, 2)
        self.assertEqual(calls, ["pytest -q tests/test_gone.py", "pytest -q tests/test_new.py"])
        self.assertEqual(len(probs), 1)
        self.assertIn(f"{TASK_1}", probs[0])

    def test_an_exit_that_the_project_calls_empty_is_a_problem(self):
        Path(self.root, "pipeline.json").write_text('{"affected_test_empty_exits": [5]}', encoding="utf-8")
        self.task(f"{TASK_1}", "runner web/page.test.ts -m browser")
        run, _ = self.fake({"runner web/page.test.ts -m browser": (5, "0 selected")})
        _n, probs = plan_testrun.testrun_stage(self.d, self.root, runner=run)
        self.assertEqual(len(probs), 1)
        self.assertIn("matched no test", probs[0])

    def test_skips_webtest_and_report(self):
        self.task(f"{TASK_1}", "pytest -q x", kind="webtest")
        self.task(f"{TASK_2}", "pytest -q y", kind="report")
        run, calls = self.fake({})
        self.assertEqual(plan_testrun.testrun_stage(self.d, self.root, runner=run), (0, []))
        self.assertEqual(calls, [])

    def test_cleans_up_worktree(self):
        self.task(f"{TASK_1}", "pytest -q x")
        self.task(f"{TASK_2}", "pytest -q y")
        run, _ = self.fake({"pytest -q x": (0, "1 passed"), "pytest -q y": (0, "1 passed")})
        plan_testrun.testrun_stage(self.d, self.root, runner=run)
        wl = subprocess.run(["git", "-C", self.root, "worktree", "list"], capture_output=True, text=True, check=True).stdout
        self.assertEqual(len(wl.strip().splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
