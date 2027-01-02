"""What decides the audits of a stage (audit_shape): the changed lines of its first round, and the record every later round reads."""

import argparse
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.audit_shape import shape_of
from pipeline.configuration import EV_AUDIT_SHAPE, SMALL_AUDIT_LINES_KEY, SMALL_AUDIT_MAX_LINES, project
from pipeline.util import read_jsonl
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp


class ShapeStage(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        git(self.d, "init", "-q", "-b", "master")
        self.put(".gitignore", ".work/\n")
        self.put("old.txt", "check_permission(user)\nplain\n")
        self.save()
        git(self.d, "checkout", "-q", "-b", "stage/s")
        Path(self.d, ".work/s").mkdir(parents=True)
        self.a = argparse.Namespace(dir=self.d, stage="s")
        self.cfg = {**project(self.d), "branch_work": "stage/s", "branch_release": "master"}
        self.evs: list[dict] = []

    def put(self, name, text):
        path = Path(self.d, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def save(self):
        git(self.d, "add", "-A")
        git(self.d, "commit", "-qm", "x")

    def shape(self, **cfg):
        return shape_of(self.a, {**self.cfg, **cfg}, self.evs, self.d)


class SizeTest(ShapeStage):
    def test_the_limit_counts_changed_lines_and_includes_itself(self):
        self.put("new.txt", "a\n" * 9)
        self.put("old.txt", "check_permission(user)\n")  # one line removed: 10 in all
        self.save()
        for limit, small in ((10, True), (9, False)):
            with self.subTest(limit):
                self.evs = []
                got = self.shape(**{SMALL_AUDIT_LINES_KEY: limit})
                self.assertEqual((got.lines, got.small), (10, small))

    def test_the_default_is_the_named_constant_and_zero_is_off(self):
        self.assertEqual(self.cfg[SMALL_AUDIT_LINES_KEY], SMALL_AUDIT_MAX_LINES)
        self.put("new.txt", "a\n")
        self.save()
        self.assertFalse(self.shape(**{SMALL_AUDIT_LINES_KEY: 0}).small)

    def test_a_diff_nobody_can_read_is_not_small(self):
        got = shape_of(self.a, {**self.cfg, "branch_work": "gone"}, self.evs, self.d)
        self.assertEqual((got.small, got.sec, got.lines), (False, True, None))

    def test_a_change_in_a_second_repo_is_not_small(self):
        self.put("new.txt", "a\n")
        self.save()
        self.put(".work/s/task-1.md", "# task-1\n")
        self.put(".work/s/patches/task-1__lib.patch", "diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n")
        self.assertEqual((self.shape().small, self.evs[0]["why"]), (False, "a second repo changed"))


class RecordTest(ShapeStage):
    def test_it_is_decided_once_and_survives_the_branch_and_the_task_files(self):
        self.put("new.txt", "a\n")
        self.save()
        first = self.shape()
        self.assertEqual((first.small, first.sec), (True, False))
        git(self.d, "checkout", "-q", "master")
        git(self.d, "branch", "-D", "stage/s")
        self.assertEqual(self.shape(), first)
        self.evs = read_jsonl(f"{self.d}/.work/s/orch.jsonl")
        self.assertEqual(self.shape(), first)
        self.assertEqual([e["ev"] for e in self.evs], [EV_AUDIT_SHAPE])
        self.assertNotIn("task", self.evs[0])

    def test_a_log_of_an_older_version_says_it_by_its_audits(self):
        for roles, small, sec in ((["arch-auditor"], True, False), (["arch-auditor", "sec-auditor"], False, True)):
            with self.subTest(roles):
                self.evs = [{"ev": "dispatch", "task": f"audit-{r}", "role": r} for r in roles]
                self.assertEqual((self.shape().small, self.shape().sec), (small, sec))


class OldSettingTest(unittest.TestCase):
    def test_the_old_name_in_the_project_file_is_an_error_with_the_new_place(self):
        d = tracked_mkdtemp()
        Path(d, "pipeline.json").write_text('{"small_batch_audit_max_tasks": 4}', encoding="utf-8")
        with self.assertRaisesRegex(Exception, "small_audit_max_lines"), mock.patch.dict("os.environ"):
            project(d)


if __name__ == "__main__":
    unittest.main()
