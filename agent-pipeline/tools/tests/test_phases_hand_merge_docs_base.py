"""Lead hand-merge message names the squash subject form; final-docs brief treats a base-red check as BASE-RED, not BLOCKED."""

import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import phases

DOCS_WRITER = os.path.join(os.path.dirname(TOOLS), "agents", "docs-writer.md")
SUBJECT_FORM = "<type>(<area>): <what>"


class HandMergeSubject(unittest.TestCase):
    def _gh_down_message(self):
        a = SimpleNamespace(stage="s1", feature=None, dir=".")
        cfg = {"branch_release": "main"}
        with (
            mock.patch.object(phases.pr_mode, "derived", return_value=True),
            mock.patch.object(phases.pr_mode, "pr_active", return_value=False),
            mock.patch.object(phases.pr_mode, "gh_down", return_value=True),
            mock.patch.object(phases.pr_mode, "down_reason", return_value="gh is not logged in"),
        ):
            return phases._release_message(a, cfg, "s1")

    def test_gh_down_message_names_squash_subject_form(self):
        self.assertIn(SUBJECT_FORM, self._gh_down_message())

    def test_pr_message_and_gh_down_message_share_the_subject_constant(self):
        self.assertIn(phases.SUBJECT_FORM, self._gh_down_message())
        self.assertEqual(phases.SUBJECT_FORM, SUBJECT_FORM)


class DocsStepBaseRed(unittest.TestCase):
    def _step_text(self, release_branch):
        with tempfile.TemporaryDirectory() as root:
            a = SimpleNamespace(stage="s1", dir=root)
            return phases._docs_step(a, {"branch_release": release_branch})["prompt"]

    def test_brief_names_base_red_line_and_done_verdict(self):
        text = self._step_text("main")
        self.assertIn("BASE-RED", text)
        self.assertIn("identical output", text)
        self.assertIn("VERDICT: DONE", text)

    def test_brief_keeps_blocked_for_failures_that_differ_or_name_a_changed_file(self):
        text = self._step_text("main")
        self.assertIn("differs from the base", text)
        self.assertIn("names a changed file", text)
        self.assertIn("BLOCKED", text)

    def test_base_branch_comes_from_project_config(self):
        text = self._step_text("release-x")
        base_sentence = text[text.index("BASE-RED") - 300 : text.index("BASE-RED") + 300]
        self.assertIn("release-x", base_sentence)
        self.assertNotIn("`main`", text)


class DocsWriterBaseRed(unittest.TestCase):
    def test_agent_file_states_the_base_red_rule(self):
        with open(DOCS_WRITER, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("BASE-RED", text)
        self.assertIn("identical output", text)


if __name__ == "__main__":
    unittest.main()
