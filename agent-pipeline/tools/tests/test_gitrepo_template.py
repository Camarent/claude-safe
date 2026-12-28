"""fresh_repo hands out a copy of the per-process template: a commit in one copy is not seen in another copy or in the template,
and the template is removed when its process exits."""

import os
import subprocess
import sys
import unittest
from pathlib import Path

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from tests.support.gitrepo import fresh_repo, git, template_repo
from tests.support.tmpdirs import tracked_mkdtemp


def has_head(repo: str) -> bool:
    return git(repo, "rev-parse", "--verify", "-q", "HEAD", check=False) != ""


class GitRepoTemplateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tracked_mkdtemp()

    def test_commit_in_one_copy_is_not_in_another_copy_or_template(self):
        a = fresh_repo(f"{self.tmp}/a", "dev")
        b = fresh_repo(f"{self.tmp}/b", "dev")
        Path(a, "f").write_text("x")
        git(a, "add", "f")
        git(a, "commit", "-qm", "i")
        self.assertTrue(has_head(a))
        self.assertFalse(has_head(b))
        self.assertFalse(has_head(template_repo()))

    def test_copy_is_not_the_template(self):
        copy = fresh_repo(f"{self.tmp}/c", "dev")
        self.assertNotEqual(copy, template_repo())
        self.assertFalse(os.path.samefile(copy, template_repo()))

    def test_copy_has_branch_set(self):
        copy = fresh_repo(f"{self.tmp}/d", "feature")
        self.assertEqual(git(copy, "symbolic-ref", "--short", "HEAD"), "feature")

    def test_template_removed_when_process_exits(self):
        code = "from tests.support.gitrepo import template_repo; print(template_repo())"
        home = tracked_mkdtemp()
        env = {**os.environ, "HOME": home}
        out = subprocess.run([sys.executable, "-c", code], cwd=TOOLS, env=env, capture_output=True, text=True, check=True).stdout.strip()
        self.assertTrue(out)
        self.assertFalse(os.path.exists(out))
        self.assertEqual(os.listdir(home), [])
