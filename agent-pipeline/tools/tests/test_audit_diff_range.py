"""Audit range: every audit brief names the stage's base sha, head sha and changed files; a long list goes to a file the brief points to; a merged and deleted work branch still gives its range from the squash commit."""

import argparse
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_format
from tests.support.tmpdirs import tracked_mkdtemp

CFG = {"audit_file": "AUDIT.md", "branch_release": "master", "branch_work": "dev", "repo": None}
FLAGS = {"ui": False, "effort": None, "why": ""}
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]


def git(repo, *args) -> str:
    return subprocess.run([*GIT, "-C", repo, *args], check=True, capture_output=True, text=True).stdout.strip()


class StageRangeTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        git(self.repo, "init", "-q", "-b", "master")
        self.commit_file("a.txt", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        os.makedirs(os.path.join(self.repo, ".work", "f"))
        with open(os.path.join(self.repo, ".work", "f", "base.txt"), "w", encoding="utf-8") as fh:
            fh.write(self.base + "\n")
        git(self.repo, "checkout", "-q", "-b", "dev")
        self.commit_file("b.txt", "stage work")
        self.a = argparse.Namespace(dir=self.repo, stage="f", branch=None)

    def commit_file(self, name, msg):
        with open(os.path.join(self.repo, name), "w", encoding="utf-8") as fh:
            fh.write(msg + "\n")
        git(self.repo, "add", name)  # only the named file: the stage's base.txt stays untracked
        git(self.repo, "commit", "-q", "-m", msg)

    def squash_and_delete_dev(self):
        git(self.repo, "checkout", "-q", "master")
        git(self.repo, "merge", "-q", "--squash", "dev")
        git(self.repo, "commit", "-q", "-m", "feat(f): squash of the stage")
        git(self.repo, "branch", "-q", "-D", "dev")

    def test_note_names_base_head_and_changed_files(self):
        rng = audit_format.stage_range(self.a, CFG, self.repo)
        note = audit_format.range_note(self.a, CFG, rng)
        self.assertEqual(rng.base, self.base)
        self.assertEqual(rng.head, git(self.repo, "rev-parse", "dev"))
        self.assertIn(self.base, note)
        self.assertIn(rng.head, note)
        self.assertIn("b.txt", note)

    def test_note_tells_auditor_to_skip_the_whole_repo(self):
        note = audit_format.range_note(self.a, CFG, audit_format.stage_range(self.a, CFG, self.repo))
        self.assertIn("not the whole repo", note)

    def test_range_survives_deleted_branch_via_squash_commit(self):
        self.squash_and_delete_dev()
        rng = audit_format.stage_range(self.a, CFG, self.repo)
        self.assertEqual(rng.head, git(self.repo, "rev-parse", "master"))
        self.assertEqual(rng.base, self.base)
        self.assertEqual(rng.files, ["b.txt"])

    def test_backlog_commit_naming_the_stage_in_a_word_is_not_the_head(self):
        self.squash_and_delete_dev()
        squash = git(self.repo, "rev-parse", "master")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "docs(readme): fix typo")
        rng = audit_format.stage_range(self.a, CFG, self.repo)
        self.assertEqual(rng.head, squash)

    def test_long_list_goes_to_file_the_note_points_to(self):
        self.commit_file("c.txt", "more work")
        cfg = dict(CFG, auditor_max_list_files=1)
        note = audit_format.range_note(self.a, cfg, audit_format.stage_range(self.a, cfg, self.repo))
        listing = os.path.join(self.repo, ".work", "f", "audits", "changed-files.txt")
        with open(listing, encoding="utf-8") as fh:
            self.assertEqual(fh.read().split(), ["b.txt", "c.txt"])
        self.assertIn("changed-files.txt", note)
        self.assertNotIn("b.txt", note)

    def test_short_list_is_inline_and_writes_no_file(self):
        note = audit_format.range_note(self.a, CFG, audit_format.stage_range(self.a, CFG, self.repo))
        self.assertIn("b.txt", note)
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".work", "f", "audits", "changed-files.txt")))

    def test_audit_brief_carries_the_range(self):
        rng = audit_format.stage_range(self.a, CFG, self.repo)
        prompt = audit_format.audit_prompt(self.a, CFG, FLAGS, False, audit_format.PromptSpec("arch", "arch-auditor", "", None, rng=rng))
        self.assertIn(self.base, prompt)
        self.assertIn("b.txt", prompt)


if __name__ == "__main__":
    unittest.main()
