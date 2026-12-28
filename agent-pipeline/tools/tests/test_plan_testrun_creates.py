"""plan.py testrun: a no-match Test line is accepted when the task creates every test file it names (listed in Predicted paths, absent at HEAD); a name the task does not list still fails. The Test lines are the forms fixed in stages retry-hardening, parallel-graph and later-clear-2, copied inline: the test never reads .work."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_testrun

TASK = "task-1"
NO_MATCH = 3


def no_match(wt, cmd, env):
    """Runner stub: every Test line exits with the no-match code; the HEAD worktree, command and env are not inspected."""
    assert wt and cmd and env is not None
    return NO_MATCH, ""


# (stage, Test line, Predicted paths the task lists): the created test files are listed; none exists at HEAD
REAL_LINES = [
    (
        "retry-hardening",
        "scripts/dev.sh test '*test_worktree_refresh*.py' test_retry_refresh.py test_retry_pick.py",
        [
            "agent-pipeline/tools/tests/test_worktree_refresh_untracked.py",
            "agent-pipeline/tools/tests/test_retry_refresh.py",
            "agent-pipeline/tools/tests/test_retry_pick.py",
        ],
    ),
    (
        "parallel-graph",
        "scripts/dev.sh test '*test_merge_wave*.py'",
        ["agent-pipeline/tools/tests/test_merge_wave.py"],
    ),
    (
        "later-clear-2",
        "scripts/dev.sh test 'agent-pipeline/tools/tests/test_testrun*' test_audit_ui_e2e.py",
        ["agent-pipeline/tools/tests/test_audit_ui_e2e.py"],
    ),
]


class Creates(unittest.TestCase):
    def setUp(self):
        # an empty directory stands for the HEAD worktree: no test file of the task exists there
        self.wt = tempfile.mkdtemp(prefix="synthetic-head-")
        self.addCleanup(shutil.rmtree, self.wt, True)

    def test_real_lines_accepted(self):
        for stage, cmd, predicted in REAL_LINES:
            with self.subTest(stage):
                self.assertEqual(plan_testrun.judge(TASK, cmd, NO_MATCH, "", predicted, self.wt), "")

    def test_new_file_forms_accepted(self):
        # the four forms of a new test file: bare name, quoted glob ending in .py, quoted glob ending in *, full path
        predicted = ["agent-pipeline/tools/tests/test_new_x.py"]
        forms = [
            "scripts/dev.sh test test_new_x.py",
            "scripts/dev.sh test '*test_new_x*.py'",
            "scripts/dev.sh test '*test_new_x*'",
            "scripts/dev.sh test agent-pipeline/tools/tests/test_new_x.py",
        ]
        for cmd in forms:
            with self.subTest(cmd=cmd):
                self.assertEqual(plan_testrun.judge(TASK, cmd, NO_MATCH, "", predicted, self.wt), "")

    def test_default_queue_runner_line_accepted(self):
        cmd = "cs-qrun -- scripts/dev.sh test test_new_x.py"
        self.assertEqual(plan_testrun.judge(TASK, cmd, NO_MATCH, "", ["tests/test_new_x.py"], self.wt), "")

    def test_decoy_unlisted_still_rejected(self):
        # the name is not in Predicted paths and not at HEAD: still the no-match problem
        cmd = "scripts/dev.sh test test_unlisted_new.py"
        msg = plan_testrun.judge(TASK, cmd, NO_MATCH, "", ["agent-pipeline/tools/tests/test_other.py"], self.wt)
        self.assertIn(TASK, msg)
        self.assertIn("matched no test", msg)

    def test_listed_but_present_at_head_rejected(self):
        # the test file exists at HEAD: the task does not create it, so the no-match stays a problem
        open(os.path.join(self.wt, "test_exists.py"), "w").close()
        cmd = "scripts/dev.sh test test_exists.py"
        self.assertIn(TASK, plan_testrun.judge(TASK, cmd, NO_MATCH, "", ["test_exists.py"], self.wt))

    def test_no_predicted_paths_rejected(self):
        cmd = "scripts/dev.sh test test_new.py"
        self.assertIn(TASK, plan_testrun.judge(TASK, cmd, NO_MATCH, "", (), self.wt))


class StageCreates(unittest.TestCase):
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
            f.write(f"## Tasks\n- [ ] {TASK} one - owner: haiku - review: wave W1, haiku\n\n## Graph\nwave 1: {TASK}\n")

    def write_task(self, test, predicted):
        with open(os.path.join(self.d, TASK + ".md"), "w") as f:
            f.write(f"Type: code\nPredicted paths: {predicted}\nTest: {test}\n")

    def test_created_test_accepted_end_to_end(self):
        self.write_task("pytest -q test_made_now.py", "tests/test_made_now.py")
        n, probs = plan_testrun.testrun_stage(self.d, self.root, runner=no_match)
        self.assertEqual((n, probs), (1, []))

    def test_unlisted_name_end_to_end_rejected(self):
        self.write_task("pytest -q test_ghost.py", "tests/test_made_now.py")
        n, probs = plan_testrun.testrun_stage(self.d, self.root, runner=no_match)
        self.assertEqual(n, 1)
        self.assertEqual(len(probs), 1)
        self.assertIn(TASK, probs[0])


if __name__ == "__main__":
    unittest.main()
