"""worktree_merge.adds_no_content: a job counts as empty only when the target already holds each file it changed."""

import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import worktree_merge

BASE = "base"
TARGET = "stage"
JOB = "job"


def git(repo, *cmd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *cmd], cwd=repo, check=True, capture_output=True)


def write(repo, name, text):
    with open(os.path.join(repo, name), "w", encoding="utf-8") as fh:
        fh.write(text)


def commit(repo, branch, changes):
    """Commit `changes` ({file: text or None for delete}) on `branch`, which must exist."""
    git(repo, "checkout", "-q", branch)
    for name, text in changes.items():
        if text is None:
            git(repo, "rm", "-q", name)
        else:
            write(repo, name, text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", f"{branch}: {', '.join(changes)}")


class AddsNoContent(unittest.TestCase):
    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = unittest.mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = tmp.name
        git(self.repo, "init", "-q", "-b", BASE)
        write(self.repo, "shared.txt", "one\n")
        write(self.repo, "a.md", "doc\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        git(self.repo, "branch", TARGET)
        git(self.repo, "branch", JOB)

    def test_two_jobs_appending_one_file_keep_the_other_side_is_not_empty(self):
        # job-1 is already in the target; job-2 appended its own line to the same file
        commit(self.repo, TARGET, {"shared.txt": "one\nfrom-job-1\n"})
        commit(self.repo, JOB, {"shared.txt": "one\nfrom-job-2\n"})
        self.assertFalse(worktree_merge.adds_no_content(self.repo, TARGET, JOB))

    def test_job_already_contained_in_target_is_empty(self):
        commit(self.repo, JOB, {"shared.txt": "one\nfrom-job\n"})
        commit(self.repo, TARGET, {"shared.txt": "one\nfrom-job\n"})
        self.assertTrue(worktree_merge.adds_no_content(self.repo, TARGET, JOB))

    def test_file_the_job_adds_that_target_lacks_is_not_empty(self):
        commit(self.repo, JOB, {"new.txt": "fresh\n"})
        self.assertFalse(worktree_merge.adds_no_content(self.repo, TARGET, JOB))

    def test_non_ascii_file_the_job_adds_that_target_lacks_is_not_empty(self):
        # git quotes non-ASCII names unless -z is used; the quoted name must not compare equal
        commit(self.repo, JOB, {"café.md": "fresh\n"})
        self.assertFalse(worktree_merge.adds_no_content(self.repo, TARGET, JOB))

    def test_job_deleting_a_file_target_already_deleted_is_empty(self):
        commit(self.repo, TARGET, {"shared.txt": None})
        commit(self.repo, JOB, {"shared.txt": None})
        self.assertTrue(worktree_merge.adds_no_content(self.repo, TARGET, JOB))

    def test_job_renaming_a_file_target_gains_new_name_and_keeps_old_is_not_empty(self):
        # job renames a.md -> b.md; target already has b.md (same content) but still has a.md
        git(self.repo, "checkout", "-q", JOB)
        git(self.repo, "mv", "a.md", "b.md")
        git(self.repo, "commit", "-q", "-m", "job: rename a.md to b.md")
        commit(self.repo, TARGET, {"b.md": "doc\n"})
        self.assertFalse(worktree_merge.adds_no_content(self.repo, TARGET, JOB))

    def test_job_with_no_changes_is_empty(self):
        self.assertTrue(worktree_merge.adds_no_content(self.repo, TARGET, JOB))


if __name__ == "__main__":
    unittest.main()
