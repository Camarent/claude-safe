import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_base, pr_release
from tests.support.release_generic import GenericCase


class FallbackTitle(GenericCase):
    """A stage TASKS.md with no valid pr-title line: the squash title falls back to chore(...), which is a patch release."""

    def setUp(self):
        super().setUp()
        self.w(".work/s/TASKS.md", "goal: add x\n")

    def test_fallback_title_is_chore_and_gives_a_patch(self):
        self.assertEqual(pr_base._merge_title(self.d, "s", "stage/s"), "chore(s): add x")
        self.assertEqual(pr_release._due_level(self.d, self.cfg, "s", "stage/s"), "patch")

    def test_fallback_title_bumps_a_patch(self):
        self.assertEqual(self.bump(), "patch bump v0.1.5 -> v0.1.6 (VERSION)")


class SeamTest(GenericCase):
    """_version_bump and _release both read the stage TASKS.md pr-title, not the merged PR title."""

    def test_feat_title_bump_commits_minor_then_docs_title_release_creates_no_tag(self):
        self.set_title("feat(x): a")
        self.assertEqual(self.bump(), "minor bump v0.1.5 -> v0.2.0 (VERSION)")
        self.assertEqual(self.out("log", "-1", "--format=%s"), "chore(release): v0.2.0")
        self.set_title("docs(x): a")
        self.land()
        self.assertEqual(self.release(), "no release due: docs is not release-worthy")
        self.assertEqual(self.out("tag", "-l"), "")
