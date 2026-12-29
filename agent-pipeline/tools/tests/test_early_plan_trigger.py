"""early_plan_tree: a detached worktree at a fixed commit, its scratch layout and its cleanup, and testrun_stage built from a ref.
Synthetic git repos under a temp dir; HOME points at a temp dir for every child, so no real home is read or written."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import early_plan_tree, plan_testrun
from pipeline.configuration import WORK_DIR

TASK_1 = "task-1"
FIRST_FILE = "f.txt"
LATER_FILE = "g.txt"


def git(repo, *args) -> str:
    """Run git in REPO with the test identity; -> stdout."""
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True).stdout.strip()


def make_repo(path) -> str:
    """A git repo at PATH with one commit that holds FIRST_FILE; -> the commit id."""
    os.makedirs(path, exist_ok=True)
    git(path, "init", "-q")
    git(path, "config", "user.email", "t@t")
    git(path, "config", "user.name", "t")
    with open(os.path.join(path, FIRST_FILE), "w") as f:
        f.write("first\n")
    git(path, "add", FIRST_FILE)
    git(path, "commit", "-qm", "first")
    return git(path, "rev-parse", "HEAD")


def add_later_commit(path) -> None:
    """Commit LATER_FILE on top of the repo at PATH: the commit a tree at the first commit must not hold."""
    with open(os.path.join(path, LATER_FILE), "w") as f:
        f.write("later\n")
    git(path, "add", LATER_FILE)
    git(path, "commit", "-qm", "later")


class TreeAtCommit(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-tree-")
        self.addCleanup(shutil.rmtree, self.root, True)
        home = tempfile.mkdtemp(prefix="synthetic-home-")
        self.addCleanup(shutil.rmtree, home, True)
        patcher = mock.patch.dict(os.environ, {"HOME": home})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.repo = os.path.join(self.root, "repo")
        self.first = make_repo(self.repo)
        add_later_commit(self.repo)

    def worktrees(self) -> list[str]:
        return git(self.repo, "worktree", "list").splitlines()

    def test_tree_holds_the_commit_not_the_later_head(self):
        with early_plan_tree.early_plan_tree(self.repo, self.first) as cwd:
            self.assertTrue(os.path.isfile(os.path.join(cwd, FIRST_FILE)))
            self.assertFalse(os.path.exists(os.path.join(cwd, LATER_FILE)))

    def test_work_dir_link_lands_task_files_in_the_main_work_dir(self):
        with early_plan_tree.early_plan_tree(self.repo, self.first) as cwd:
            link = os.path.join(cwd, WORK_DIR)
            self.assertTrue(os.path.islink(link))
            with open(os.path.join(link, "task-1.md"), "w") as f:
                f.write("task\n")
            self.assertTrue(os.path.isfile(os.path.join(self.repo, WORK_DIR, "task-1.md")))

    def test_removes_tree_and_worktree_on_exit(self):
        with early_plan_tree.early_plan_tree(self.repo, self.first) as cwd:
            self.assertEqual(len(self.worktrees()), 2)
        self.assertFalse(os.path.exists(cwd))
        self.assertEqual(len(self.worktrees()), 1)

    def test_removes_tree_on_error_and_keeps_the_link_target(self):
        work = os.path.join(self.repo, WORK_DIR)
        os.makedirs(work)
        with self.assertRaises(RuntimeError), early_plan_tree.early_plan_tree(self.repo, self.first) as cwd:
            raise RuntimeError("planner failed")
        self.assertFalse(os.path.exists(cwd))
        self.assertEqual(len(self.worktrees()), 1)
        self.assertTrue(os.path.isdir(work))

    def test_bad_commit_raises_and_leaves_nothing(self):
        with self.assertRaises(RuntimeError), early_plan_tree.early_plan_tree(self.repo, "0" * 40):
            pass
        self.assertEqual(len(self.worktrees()), 1)


class SubfolderLayout(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-tree-")
        self.addCleanup(shutil.rmtree, self.root, True)
        home = tempfile.mkdtemp(prefix="synthetic-home-")
        self.addCleanup(shutil.rmtree, home, True)
        patcher = mock.patch.dict(os.environ, {"HOME": home})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.workspace = os.path.join(self.root, "ws")
        self.repo = os.path.join(self.workspace, "repo")
        self.first = make_repo(self.repo)
        self.other = os.path.join(self.workspace, "other")
        os.makedirs(self.other)
        with open(os.path.join(self.other, "keep.txt"), "w") as f:
            f.write("keep\n")

    def test_scratch_holds_tree_under_repo_name_and_links_other_entries(self):
        with early_plan_tree.early_plan_tree(self.repo, self.first, workspace=self.workspace) as cwd:
            self.assertTrue(os.path.isfile(os.path.join(cwd, "repo", FIRST_FILE)))
            self.assertTrue(os.path.islink(os.path.join(cwd, "other")))
            self.assertTrue(os.path.isfile(os.path.join(cwd, "other", "keep.txt")))
            self.assertTrue(os.path.islink(os.path.join(cwd, "repo", WORK_DIR)))

    def test_exit_removes_scratch_and_keeps_link_targets(self):
        with early_plan_tree.early_plan_tree(self.repo, self.first, workspace=self.workspace) as cwd:
            pass
        self.assertFalse(os.path.exists(cwd))
        self.assertTrue(os.path.isfile(os.path.join(self.other, "keep.txt")))
        self.assertTrue(os.path.isdir(self.repo))
        self.assertEqual(len(git(self.repo, "worktree", "list").splitlines()), 1)

    def test_repo_outside_workspace_is_refused(self):
        with (
            self.assertRaises(ValueError),
            early_plan_tree.early_plan_tree(self.repo, self.first, workspace=os.path.join(self.workspace, "other")),
        ):
            pass


class TestrunFromRef(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-testrun-")
        self.addCleanup(shutil.rmtree, self.root, True)
        home = tempfile.mkdtemp(prefix="synthetic-home-")
        self.addCleanup(shutil.rmtree, home, True)
        patcher = mock.patch.dict(os.environ, {"HOME": home})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)
        self.first = make_repo(self.root)
        add_later_commit(self.root)
        with open(os.path.join(self.d, TASK_1 + ".md"), "w") as f:
            f.write(f"Type: code\nPredicted paths: {FIRST_FILE}\nTest: pytest -q x\n")
        with open(os.path.join(self.d, "TASKS.md"), "w") as f:
            f.write(f"## Tasks\n- [ ] {TASK_1} one - owner: haiku - review: wave W1, haiku\n\n## Graph\nwave 1: {TASK_1}\n")

    def seen_files(self, **kwargs) -> dict:
        """Run testrun_stage with a runner that records which files its worktree holds; -> the record."""
        seen = {}

        def run(wt, cmd, env):
            seen["later"] = os.path.exists(os.path.join(wt, LATER_FILE))
            return 0, "1 passed"

        plan_testrun.testrun_stage(self.d, self.root, runner=run, **kwargs)
        return seen

    def test_default_ref_is_head(self):
        self.assertTrue(self.seen_files()["later"])

    def test_ref_builds_the_worktree_from_that_commit(self):
        self.assertFalse(self.seen_files(ref=self.first)["later"])


if __name__ == "__main__":
    unittest.main()
