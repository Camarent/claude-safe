"""plan.py testrun: a Test line runs with the project's test_env, and a setup failure (a missing module or file the task does not predict) is a problem; an assertion failure and a module the task creates stay accepted. Fake runners only: no real test suite runs."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_testrun

TASK_1 = "task-1"
TASK_2 = "task-2"
TEST_ENV_KEY = "SYNTH_ROOT"
TEST_ENV_DIR = "fixtures/root"
MODULE_GONE = "ModuleNotFoundError: No module named 'pipeline.gone'"
MODULE_NEW = "ModuleNotFoundError: No module named 'pipeline.new_mod'"
FILE_GONE = "FileNotFoundError: [Errno 2] No such file or directory: 'config/gone.json'"
PREDICTED_OTHER = ("agent-pipeline/tools/pipeline/plan_testrun.py",)
PREDICTED_NEW_MODULE = ("agent-pipeline/tools/pipeline/new_mod.py",)
PREDICTED_NEW_DIR = ("agent-pipeline/tools/pipeline/newpkg/",)
PREDICTED_NEW_PACKAGE = ("agent-pipeline/tools/pipeline/sub/__init__.py",)


COMPARISONS = {  # what each runner prints for a failed comparison of 'BUILD_ID not set' with 'BUILD_ID missing'
    "pytest": """=================================== FAILURES ===================================
____________________________________ T.test_a ____________________________________

self = <test_x.T testMethod=test_a>

>   def test_a(self): self.assertEqual(msg(), 'BUILD_ID missing')
E   AssertionError: 'BUILD_ID not set' != 'BUILD_ID missing'
E   - BUILD_ID not set
E   + BUILD_ID missing

test_x.py:4: AssertionError
____________________________________ T.test_l ____________________________________
E   AssertionError: Lists differ: ['BUILD_ID not set', 'a'] != ['BUILD_ID missing', 'a']
E   
E   First differing element 0:
E   'BUILD_ID not set'
E   'BUILD_ID missing'
E   
E   - ['BUILD_ID not set', 'a']
E   ?             ^^^^^^
E   
E   + ['BUILD_ID missing', 'a']

test_x.py:5: AssertionError
=========================== short test summary info ============================
FAILED test_x.py::T::test_l - AssertionError: Lists differ: ['BUILD_ID not set...
""",
    "node": """test at x.test.mjs:3:1
✖ x (1.341643ms)
  AssertionError [ERR_ASSERTION]: Expected values to be strictly equal:
  + actual - expected
  
  + 'BUILD_ID not set'
  - 'BUILD_ID missing'
             ^
  
      at TestContext.<anonymous> (file:///r/x.test.mjs:3:16) {
    actual: 'BUILD_ID not set',
    expected: 'BUILD_ID missing',
""",
    "gtest": """x_test.cc:5: Failure
Expected equality of these values:
  msg()
    Which is: "BUILD_ID not set"
  "BUILD_ID missing"
""",
    "cargo": """assertion `left == right` failed
  left: "BUILD_ID not set"
 right: "BUILD_ID missing"
""",
    "jest": """    expect(received).toBe(expected) // Object.is equality

    Expected: "BUILD_ID missing"
    Received: "BUILD_ID not set"
""",
    "vitest": """AssertionError: expected 'BUILD_ID not set' to be 'BUILD_ID missing' // Object.is equality

- Expected
+ Received

- BUILD_ID missing
+ BUILD_ID not set
""",
}


class Repo(unittest.TestCase):
    """A throwaway git repo with two code tasks in its stage folder."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-testrun-setup-")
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
                f"## Tasks\n- [ ] {TASK_1} one - owner: haiku - review: wave W1, haiku\n- [ ] {TASK_2} two - owner: haiku - review: wave W1, haiku\n\n## Graph\nwave 1: {TASK_1}, {TASK_2}\n"
            )

    def task(self, tid, test, predicted="f.txt"):
        with open(os.path.join(self.d, tid + ".md"), "w") as f:
            f.write(f"Type: code\nPredicted paths: {predicted}\nTest: {test}\n")


class RunnerEnv(Repo):
    def test_line_runs_with_project_test_env(self):
        with open(os.path.join(self.root, "pipeline.json"), "w") as f:
            json.dump({"test_env": {TEST_ENV_KEY: TEST_ENV_DIR}}, f)
        self.task(TASK_1, "pytest -q x")
        calls = []

        def run(wt, cmd, env=None):
            calls.append((cmd, wt, env))
            return 0, "1 passed"

        plan_testrun.testrun_stage(self.d, self.root, runner=run)
        self.assertEqual(len(calls), 1)
        _, wt, env = calls[0]
        # the value is absolute against the throwaway worktree, the folder the line runs in
        self.assertEqual(env[TEST_ENV_KEY], os.path.normpath(os.path.join(wt, TEST_ENV_DIR)))


class WorktreeSetup(Repo):
    def configure(self, command):
        with open(os.path.join(self.root, "pipeline.json"), "w") as f:
            json.dump({"worktree_setup": [command]}, f)
        self.task(TASK_1, "pytest -q x")

    def test_setup_runs_in_the_worktree_before_the_first_test_line(self):
        self.configure("echo ok > setup-done")
        seen = []

        def run(wt, cmd, env=None):
            seen.append(os.path.isfile(os.path.join(wt, "setup-done")))
            return 0, "1 passed"

        self.assertEqual(plan_testrun.testrun_stage(self.d, self.root, runner=run), (1, []))
        self.assertEqual(seen, [True])

    def test_failing_setup_is_a_problem_and_runs_no_test_line(self):
        self.configure("exit 3")
        calls = []

        def run(wt, cmd, env=None):
            calls.append(cmd)
            return 0, "1 passed"

        n, probs = plan_testrun.testrun_stage(self.d, self.root, runner=run)
        self.assertEqual((n, calls), (0, []))
        self.assertEqual(len(probs), 1)
        self.assertIn("exit 3", probs[0])


class Judge(unittest.TestCase):
    def test_missing_module_not_predicted_is_problem(self):
        msg = plan_testrun.judge(TASK_1, "pytest -q x", 1, MODULE_GONE, predicted=PREDICTED_OTHER)
        self.assertIn(TASK_1, msg)

    def test_missing_file_named_on_test_line_not_predicted_is_problem(self):
        msg = plan_testrun.judge(TASK_1, "pytest -q config/gone.json", 1, FILE_GONE, predicted=PREDICTED_OTHER)
        self.assertIn(TASK_1, msg)

    def test_missing_output_file_not_named_on_test_line_is_accepted(self):
        # the code under test writes this file; the Test line only checks it
        self.assertEqual(plan_testrun.judge(TASK_1, "pytest -q x", 1, FILE_GONE, predicted=PREDICTED_OTHER), "")

    def test_assertion_failure_is_accepted(self):
        self.assertEqual(plan_testrun.judge(TASK_1, "pytest -q x", 1, "AssertionError: 2 != 3", predicted=PREDICTED_OTHER), "")

    def test_import_of_predicted_module_is_accepted(self):
        self.assertEqual(plan_testrun.judge(TASK_1, "pytest -q x", 1, MODULE_NEW, predicted=PREDICTED_NEW_MODULE), "")

    def test_import_of_module_in_predicted_directory_is_accepted(self):
        msg = "ModuleNotFoundError: No module named 'pipeline.newpkg.x'"
        self.assertEqual(plan_testrun.judge(TASK_1, "pytest -q x", 1, msg, predicted=PREDICTED_NEW_DIR), "")

    def test_import_of_predicted_package_init_is_accepted(self):
        msg = "ModuleNotFoundError: No module named 'pipeline.sub'"
        self.assertEqual(plan_testrun.judge(TASK_1, "pytest -q x", 1, msg, predicted=PREDICTED_NEW_PACKAGE), "")

    def test_module_outside_predicted_directory_is_problem(self):
        msg = "ModuleNotFoundError: No module named 'pipeline.other.x'"
        self.assertIn(TASK_1, plan_testrun.judge(TASK_1, "pytest -q x", 1, msg, predicted=PREDICTED_NEW_DIR))

    def test_missing_predicted_file_is_accepted(self):
        self.assertEqual(plan_testrun.judge(TASK_1, "pytest -q x", 1, FILE_GONE, predicted=("config/gone.json",)), "")

    def test_import_of_first_module_in_a_new_package_is_accepted(self):
        msg = "ModuleNotFoundError: No module named 'pipeline.newdir'"
        self.assertEqual(plan_testrun.judge(TASK_1, "pytest -q x", 1, msg, predicted=("agent-pipeline/tools/pipeline/newdir/mod.py",)), "")

    def test_missing_existing_package_is_problem(self):
        with tempfile.TemporaryDirectory() as wt:
            os.makedirs(os.path.join(wt, "tools", "pipeline"))
            msg = "ModuleNotFoundError: No module named 'pipeline'"
            self.assertIn(TASK_1, plan_testrun.judge(TASK_1, "pytest -q x", 1, msg, predicted=("tools/pipeline/mod.py",), wt=wt))


class FileInWorktree(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.wt = os.path.join(tmp.name, "wt")
        os.makedirs(self.wt)
        self.outside = os.path.join(tmp.name, "out.json")

    def judge(self, path, predicted, cmd="pytest -q x"):
        msg = f"FileNotFoundError: [Errno 2] No such file or directory: '{path}'"
        return plan_testrun.judge(TASK_1, cmd, 1, msg, predicted=predicted, wt=self.wt)

    def test_absolute_path_of_a_predicted_file_is_accepted(self):
        self.assertEqual(self.judge(os.path.join(self.wt, "config", "new.json"), ("config/new.json",)), "")

    def test_absolute_path_of_an_unpredicted_file_is_problem(self):
        msg = self.judge(os.path.join(self.wt, "config", "gone.json"), PREDICTED_OTHER, "pytest -q config/gone.json")
        self.assertIn("`config/gone.json`", msg)

    def test_file_outside_the_worktree_is_accepted(self):
        self.assertEqual(self.judge(self.outside, PREDICTED_OTHER), "")


class Stage(Repo):
    def test_stage_rejects_setup_failure(self):
        self.task(TASK_1, "pytest -q x")
        self.task(TASK_2, "pytest -q y")

        def run(wt, cmd, env=None):
            return (1, MODULE_GONE) if cmd == "pytest -q x" else (0, "1 passed")

        n, probs = plan_testrun.testrun_stage(self.d, self.root, runner=run)
        self.assertEqual(n, 2)
        self.assertEqual(len(probs), 1)
        self.assertIn(TASK_1, probs[0])

    def set_tasks(self, bullets):
        with open(os.path.join(self.d, "TASKS.md"), "w") as f:
            f.write("## Tasks\n" + "".join(b + "\n" for b in bullets) + "\n## Graph\n")

    def run_failing(self, fail_cmd):
        # the Test line of FAIL_CMD dies on a missing new module, the others pass
        def run(wt, cmd, env=None):
            return (1, MODULE_NEW) if cmd == fail_cmd else (0, "1 passed")

        return plan_testrun.testrun_stage(self.d, self.root, runner=run)

    def test_module_predicted_by_dependency_is_accepted(self):
        self.set_tasks(["- task-1 one - review: wave W1", "- task-2 two - review: wave W2 - depends: task-1"])
        self.task(TASK_1, "pytest -q x", predicted="agent-pipeline/tools/pipeline/new_mod.py")
        self.task(TASK_2, "pytest -q y")
        n, probs = self.run_failing("pytest -q y")
        self.assertEqual((n, probs), (2, []))

    def test_module_predicted_by_dependency_two_hops_back_is_accepted(self):
        self.set_tasks(
            [
                "- task-1 one - review: wave W1",
                "- task-2 two - review: wave W2 - depends: task-1",
                "- task-3 three - review: wave W3 - depends: task-2",
            ]
        )
        self.task(TASK_1, "pytest -q x", predicted="agent-pipeline/tools/pipeline/new_mod.py")
        self.task(TASK_2, "pytest -q x2")
        self.task("task-3", "pytest -q y")
        n, probs = self.run_failing("pytest -q y")
        self.assertEqual((n, probs), (3, []))

    def test_module_no_dependency_predicts_is_problem(self):
        self.set_tasks(["- task-1 one - review: wave W1", "- task-2 two - review: wave W2 - depends: task-1"])
        self.task(TASK_1, "pytest -q x", predicted="f.txt")
        self.task(TASK_2, "pytest -q y")
        n, probs = self.run_failing("pytest -q y")
        self.assertEqual(n, 2)
        self.assertEqual(len(probs), 1)
        self.assertIn(TASK_2, probs[0])


class MissingTestEnv(Repo):
    """A Test line that needs a setting the project does not give fails on its environment, not on the missing work: testrun says so before the stage starts."""

    def run_real(self, body, done="x"):
        """The Test line runs BODY as a real unittest file of the repo at HEAD. -> the problems."""
        with open(os.path.join(self.root, "test_db.py"), "w") as f:
            f.write(f"import os\nimport unittest\n\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        {body}\n")
        for a in (["add", "test_db.py"], ["commit", "-qm", "db test"]):
            subprocess.run(["git", "-C", self.root, *a], check=True, capture_output=True)
        with open(os.path.join(self.d, TASK_1 + ".md"), "w") as f:
            f.write(f"Type: code\nPredicted paths: f.txt\nTest: python3 -m unittest test_db.py\nDone: {done}\n")
        return plan_testrun.testrun_stage(self.d, self.root)[1]

    def test_an_unset_variable_is_named_with_the_setting_that_gives_it(self):
        for body in (
            'self.assertTrue(os.environ["SYNTH_DB_URL"])',
            'self.fail("SYNTH_DB_URL is not set")',
            'self.fail("environment variable SYNTH_DB_URL is required")',
        ):
            with self.subTest(body=body):
                probs = self.run_real(body + f"  # {len(body)}")
                self.assertEqual(len(probs), 1, probs)
                self.assertIn("SYNTH_DB_URL", probs[0])
                self.assertIn("test_env", probs[0])

    def test_a_text_that_an_assertion_compares_is_no_missing_variable(self):
        self.assertEqual(self.run_real('self.assertIn("BUILD_ID not set", "")'), [])
        for line in (
            "E       assert 'BUILD_ID not set' in ''",
            '  left: "BUILD_ID not set"',
            "    expect(out).toContain('BUILD_ID not set')",
            'Expected substring: "BUILD_ID not set"',
            '    store_test.go:9: got "", want "BUILD_ID not set"',
        ):
            with self.subTest(line):
                self.assertEqual(plan_testrun.missing_env_problem("task-1", "run it", line, ""), "")

    def test_the_whole_report_of_a_failed_comparison_names_no_missing_variable(self):
        self.assertEqual(self.run_real('self.assertEqual("BUILD_ID not set", "BUILD_ID missing")'), [])
        self.assertEqual(self.run_real('self.assertEqual(["BUILD_ID not set", "a"], ["BUILD_ID missing", "a"])'), [])
        for runner, output in COMPARISONS.items():
            with self.subTest(runner):
                self.assertEqual(plan_testrun.missing_env_problem("task-1", "run it", output, ""), "")

    def test_a_missing_variable_beside_a_failed_comparison_is_still_named(self):
        for text in ("- SYNTH_DB_URL is not set\n", "Missing settings:\n- SYNTH_DB_URL is not set\n", COMPARISONS["pytest"] + "\nSYNTH_DB_URL is not set\n"):
            with self.subTest(text):
                self.assertIn("SYNTH_DB_URL", plan_testrun.missing_env_problem("task-1", "run it", text, ""))

    def test_a_database_server_that_does_not_answer_is_named(self):
        for line, name in (
            ("psql: error: could not connect to server: Connection refused", "could not connect to server"),
            ("AssertionError: DATABASE_URL environment variable is missing", "DATABASE_URL"),
        ):
            with self.subTest(line):
                self.assertIn(name, plan_testrun.missing_env_problem("task-1", "run it", line, ""))

    def test_a_database_the_default_address_does_not_reach_is_named(self):
        probs = self.run_real("raise OSError('connection to server at \"127.0.0.1\", port 1 failed: Connection refused')")
        self.assertEqual(len(probs), 1, probs)
        self.assertIn("test_env", probs[0])

    def test_with_the_setting_the_line_is_accepted(self):
        with open(os.path.join(self.root, "pipeline.json"), "w") as f:
            json.dump({"test_env": {"SYNTH_DB_URL": "x"}}, f)
        self.assertEqual(self.run_real('self.assertEqual(os.environ["SYNTH_DB_URL"], "y")'), [])

    def test_a_variable_the_task_introduces_and_a_plain_key_error_are_accepted(self):
        self.assertEqual(self.run_real('self.assertTrue(os.environ["SYNTH_DB_URL"])', done="SYNTH_DB_URL is read"), [])
        self.assertEqual(self.run_real('{}["SYNTH_KEY"]'), [])


if __name__ == "__main__":
    unittest.main()
