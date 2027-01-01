"""A DONE dev whose job branch has no commit fails the test-run step, unless the task is exempt (no code predicted, marked merged, or in the merged-task record)."""

import json
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import testrun
from pipeline import maincheck, worktree, worktree_marks, worktree_merge
from pipeline.configuration import BLOCKED, DONE, FAIL, MERGED_TASKS_LOG, NO_TEST_NOTE
from tests.support.tmpdirs import tracked_mkdtemp

STAGE, TASK = "s", "task-1"


def sh(*cmd):
    subprocess.run(["git", *cmd], check=True, capture_output=True)


class NoCommitTest(unittest.TestCase):
    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.t = tracked_mkdtemp()
        self.m = f"{self.t}/main"
        os.makedirs(self.m)
        os.makedirs(f"{self.t}/.work/{STAGE}")
        with open(f"{self.t}/pipeline.local.json", "w") as f:
            json.dump({"repo": "main", "branch_work": "dev", "worktrees": True}, f)
        sh("-C", self.m, "init", "-q", "-b", "dev")
        with open(f"{self.m}/f", "w") as f:
            f.write("x")
        sh("-C", self.m, "add", "f")
        sh("-C", self.m, "commit", "-qm", "i")
        self.job_root = worktree.create(self.t, STAGE, TASK)["root"]

    def brief(self, predicted="src/x", test=True):
        lines = [f"Predicted paths: {predicted}\n"] + (["Test: true\n"] if test else [])
        with open(f"{self.t}/.work/{STAGE}/{TASK}.md", "w") as f:
            f.write("# t\n" + "".join(lines))

    def commit_job(self):
        with open(f"{self.job_root}/g", "w") as f:
            f.write("g")
        worktree_merge.commit(self.t, STAGE, TASK, "feat(x): add g")

    def verdict(self):
        return testrun.run(STAGE, TASK, self.t, runner=mock.Mock())

    def test_empty_job_with_test_line_fails(self):
        self.brief(test=True)
        v, note = self.verdict()
        self.assertEqual(v, FAIL)
        self.assertIn("no commit", note)
        self.assertIn(self.job_root, note)

    def test_empty_job_without_test_line_fails(self):
        self.brief(test=False)
        v, note = self.verdict()
        self.assertEqual(v, FAIL)
        self.assertIn(self.job_root, note)

    def test_main_dirt_with_empty_job_is_blocked(self):
        self.brief(test=False)
        maincheck.snapshot(self.t, STAGE, TASK)
        with open(f"{self.m}/stray.txt", "w") as f:
            f.write("s")
        v, note = self.verdict()
        self.assertEqual(v, BLOCKED)
        self.assertTrue(maincheck.dirt(note))

    def test_job_with_one_commit_passes(self):
        self.brief(test=False)
        self.commit_job()
        self.assertEqual(self.verdict(), (DONE, NO_TEST_NOTE))

    def test_no_predicted_code_path_is_exempt(self):
        self.brief(predicted=".work/s/task-1.md", test=False)
        self.assertEqual(self.verdict(), (DONE, NO_TEST_NOTE))

    def test_marked_merged_job_is_exempt(self):
        self.brief(test=False)
        worktree_marks.mark_merged(self.t, STAGE, TASK)
        self.assertEqual(self.verdict(), (DONE, NO_TEST_NOTE))

    def test_task_in_merged_record_is_exempt(self):
        self.brief(test=False)
        with open(f"{self.t}/.work/{STAGE}/{MERGED_TASKS_LOG}", "w") as f:
            json.dump([TASK], f)
        self.assertEqual(self.verdict(), (DONE, NO_TEST_NOTE))

    def test_unreadable_merged_record_is_blocked(self):
        self.brief(test=False)
        with open(f"{self.t}/.work/{STAGE}/{MERGED_TASKS_LOG}", "w") as f:
            f.write("not json")
        v, note = self.verdict()
        self.assertEqual(v, BLOCKED)
        self.assertIn("merged-task record", note)
        self.assertIn("unreadable", note)


if __name__ == "__main__":
    unittest.main()
