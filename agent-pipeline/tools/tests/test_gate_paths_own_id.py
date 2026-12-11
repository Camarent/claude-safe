"""Path gate on a job branch (path_dependent_tests): the job's own task id is the `task-N` tail of the branch name (a retry suffix `-2`
allowed), so an assert on that id is flagged and an assert on another task id is not. Off a job branch every task id that is no fixture
string is flagged. A temp repo holds the test files; no claude-safe file is read."""

import os
import subprocess
import sys
import tempfile
import unittest

TOOLS = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, TOOLS)
from pipeline import gate_paths as P

IDENT = ("-c", "user.name=t", "-c", "user.email=t@t")
JOB_BRANCH = "job/later-clear/phases/01-plan-checks-task-3"
JOB_BRANCH_RETRY = "job/later-clear/phases/01-plan-checks-task-3-2"
PLAIN_BRANCH = "feature/gate-paths"


def git(cwd, *args):
    return subprocess.run(["git", *IDENT, "-C", cwd, *args], capture_output=True, text=True, check=True).stdout


class TestPathDependentOnJobBranch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        git(self.root, "init", "-q", "-b", "main")
        self.write("base.txt", "base\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "base")

    def write(self, name, text):
        with open(os.path.join(self.root, name), "w", encoding="utf-8") as f:
            f.write(text)

    def on_branch(self, branch, name, text):
        # base first, then the changed file on the branch: the scan sees it in `git diff base`
        git(self.root, "checkout", "-q", "-b", branch)
        self.write(name, text)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "change")
        return P.path_dependent_tests(self.root, "HEAD~1")

    def test_assert_on_other_task_id_is_not_flagged_on_job_branch(self):
        # C1: task-5 is another task of the stage; this job is task-3
        found = self.on_branch(JOB_BRANCH, "test_paths.py", 'def test_x(self):\n    self.assertIn("task-5", out)\n')
        self.assertEqual(found, [])

    def test_assert_on_other_task_id_is_not_flagged_on_retry_branch(self):
        # C1: the retry suffix -2 is not part of the task id
        found = self.on_branch(JOB_BRANCH_RETRY, "test_paths.py", 'def test_x(self):\n    self.assertIn("task-5", out)\n')
        self.assertEqual(found, [])

    def test_assert_on_own_task_id_is_flagged_on_job_branch(self):
        # C2: the job's own id is path-dependent in every other checkout
        found = self.on_branch(JOB_BRANCH, "test_paths.py", 'def test_x(self):\n    self.assertIn("task-3", out)\n')
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith("test_paths.py:2:"), found)

    def test_own_id_finding_says_to_bind_a_named_constant(self):
        # C2: the finding text names the fix
        found = self.on_branch(JOB_BRANCH, "test_paths.py", 'def test_x(self):\n    self.assertIn("task-3", out)\n')
        self.assertIn("named constant", found[0])

    def test_assert_on_own_id_on_retry_branch_is_flagged(self):
        # C2: the retry suffix still names the same job
        found = self.on_branch(JOB_BRANCH_RETRY, "test_paths.py", 'def test_x(self):\n    self.assertIn("task-3", out)\n')
        self.assertEqual(len(found), 1, found)

    def test_assert_on_job_folder_segment_is_flagged_on_job_branch(self):
        # C2: the job-folder path segment is still flagged
        found = self.on_branch(JOB_BRANCH, "test_paths.py", 'def test_x(self):\n    self.assertIn("/job/claude-safe", out)\n')
        self.assertEqual(len(found), 1, found)

    def test_assert_on_other_id_is_flagged_off_job_branch(self):
        # C3: off a job branch the old rule stays: an id that is no fixture string is flagged
        found = self.on_branch(PLAIN_BRANCH, "test_paths.py", 'def test_x(self):\n    self.assertIn("task-5", out)\n')
        self.assertEqual(len(found), 1, found)

    def test_assert_on_fixture_id_is_not_flagged_off_job_branch(self):
        # C3: the fixture rule still holds off a job branch
        text = 'IDS = ["task-5"]\n\ndef test_x(self):\n    self.assertIn("task-5", out)\n'
        found = self.on_branch(PLAIN_BRANCH, "test_paths.py", text)
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
