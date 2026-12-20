"""plan_entry_paths.ignored_path_problems: a non-report task's Predicted path that is git-ignored or outside the job worktree is an `ignored-path:` error (a report task is exempt). digest_pin_problems: a Goal or Done that names a container registry digest pin is a `digest-pin:` error."""

import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_entry_paths, plan_problem
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"
IGNORED_PREFIX = "ignored-path:"
DIGEST_PREFIX = "digest-pin:"


class IgnoredPathTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.d = tracked_mkdtemp()
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        Path(self.repo, ".gitignore").write_text("scratch/\n", encoding="utf-8")
        Path(self.repo, "src").mkdir()
        Path(self.repo, "src", "engine.py").write_text("x = 1\n", encoding="utf-8")
        Path(self.repo, "scratch").mkdir()
        Path(self.repo, "scratch", "out.py").write_text("x = 1\n", encoding="utf-8")

    def task(self, predicted, task_type="code"):
        text = f"Type: {task_type}\nPredicted paths: {predicted}\n"
        Path(self.d, TID + ".md").write_text(text, encoding="utf-8")
        return plan_entry_paths.ignored_path_problems(self.d, TID, self.repo)

    def test_git_ignored_predicted_path_is_error(self):
        probs = self.task("scratch/out.py")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(IGNORED_PREFIX))
        self.assertIn("scratch/out.py", probs[0])

    def test_tracked_predicted_path_passes(self):
        # decoy: a real file in the worktree, not matched by any ignore rule
        self.assertEqual(self.task("src/engine.py"), [])

    def test_path_outside_worktree_is_error(self):
        probs = self.task("../elsewhere/engine.py")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(IGNORED_PREFIX))

    def test_absolute_path_outside_worktree_is_error(self):
        probs = self.task(os.path.join(self.d, "engine.py"))
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(IGNORED_PREFIX))

    def test_report_task_is_exempt(self):
        self.assertEqual(self.task("scratch/out.py", task_type="report"), [])

    def test_kind_is_error(self):
        self.assertEqual(plan_problem.KIND_LEVELS["ignored-path"], plan_problem.ERROR)


class DigestPinTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()

    def task(self, goal, done):
        text = f"Goal: {goal}\nDone: {done}\n"
        Path(self.d, TID + ".md").write_text(text, encoding="utf-8")
        return plan_entry_paths.digest_pin_problems(self.d, TID)

    def test_digest_in_done_is_error(self):
        probs = self.task("ship the api", "image pinned as ghcr.io/acme/api@sha256:abc123")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(DIGEST_PREFIX))
        self.assertIn("ops step", probs[0])

    def test_digest_in_goal_is_error(self):
        probs = self.task("Digest Pin the base image", "test -s out/r.md")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(DIGEST_PREFIX))

    def test_plain_goal_and_done_pass(self):
        self.assertEqual(self.task("add the engine", "pytest passes"), [])

    def test_kind_is_error(self):
        self.assertEqual(plan_problem.KIND_LEVELS["digest-pin"], plan_problem.ERROR)
