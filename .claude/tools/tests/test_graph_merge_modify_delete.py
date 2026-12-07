"""pipeline.graph_merge_fix: a job whose diff touches only files the stage already deleted counts as merged (modify/delete superset)."""

import os
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import graph_merge_fix
from tests.support.tmpdirs import tracked_mkdtemp

IDENT = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
JOB = "job"


def git(root, *args):
    """Run git in ROOT with a fixed identity; any failure raises (test setup must not pass silently)."""
    subprocess.run(["git", "-c", "commit.gpgsign=false", "-C", root, *args], check=True, capture_output=True, env={**os.environ, **IDENT})


def write(root, name, text):
    with open(os.path.join(root, name), "w", encoding="utf-8") as f:
        f.write(text)


class ModifyDeleteSuperset(unittest.TestCase):
    """The base commit holds a.txt and keep.txt. The job branch changes a.txt (and keep.txt in the decoy); the stage then deletes a.txt."""

    def setUp(self):
        self.root = tracked_mkdtemp()
        git(self.root, "init", "-q", "-b", "main")
        write(self.root, "a.txt", "a\n")
        write(self.root, "keep.txt", "keep\n")
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "base")
        git(self.root, "checkout", "-q", "-b", JOB)
        write(self.root, "a.txt", "a changed by job\n")
        git(self.root, "commit", "-q", "-am", "job modifies a.txt")
        git(self.root, "checkout", "-q", "main")
        git(self.root, "rm", "-q", "a.txt")
        git(self.root, "commit", "-q", "-m", "stage deletes a.txt")
        patch = mock.patch.object(graph_merge_fix, "_repo_roots", return_value=(set(), [self.root]))
        patch.start()
        self.addCleanup(patch.stop)
        env = mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1"})
        env.start()
        self.addCleanup(env.stop)

    def holds(self):
        return graph_merge_fix._stage_holds_jobs(SimpleNamespace(), only={JOB})

    def test_job_touching_only_stage_deleted_files_is_superset(self):
        # C1: the job modifies a.txt, the stage deleted it: modify/delete conflict, but nothing the stage lacks is left
        self.assertTrue(self.holds())

    def test_job_with_a_path_still_on_stage_is_not_superset(self):
        # C2 decoy: the job also modifies keep.txt, which the stage still has: the re-merge must run
        git(self.root, "checkout", "-q", JOB)
        write(self.root, "keep.txt", "keep changed by job\n")
        git(self.root, "commit", "-q", "-am", "job modifies keep.txt")
        git(self.root, "checkout", "-q", "main")
        self.assertFalse(self.holds())

    def test_job_renaming_a_stage_deleted_file_is_not_superset(self):
        # the job renames a.txt to b.txt; the stage deleted a.txt. b.txt never reaches the stage, so the re-merge must run
        git(self.root, "checkout", "-q", "-b", "rename", "HEAD~1")
        git(self.root, "mv", "a.txt", "b.txt")
        git(self.root, "commit", "-q", "-m", "job renames a.txt to b.txt")
        git(self.root, "checkout", "-q", "main")
        self.assertFalse(graph_merge_fix._stage_holds_jobs(SimpleNamespace(), only={"rename"}))

    def test_superset_rule_names_modify_delete_case(self):
        # C3: the merge-fix prompt the merger reads names the modify/delete case
        prompt = graph_merge_fix._merge_fix_prompt(SimpleNamespace(dir=self.root, stage="stage"), "wave-1", {})
        self.assertIn("modify/delete", prompt)


if __name__ == "__main__":
    unittest.main()
