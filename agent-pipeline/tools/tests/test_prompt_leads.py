"""Prompt notes never become context leads: the index, the naming list, the explorer answer, seed leads and the Haiku fill (temp git repos; lp, the explorer and Haiku are faked)."""

import os
import shutil
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from localmodel import plan_context
from localmodel.plan_context_parts import _listed_files
from pipeline import context_fallback
from pipeline.configuration import SCOPE_NOTES_DIR
from pipeline.prompt_move import is_prompt_note_path
from search.ask_index import source_files
from tests.support.tmpdirs import tracked_mkdtemp

PROMPT = os.path.join(SCOPE_NOTES_DIR, "f-prompt.md")
OTHER_NOTE = os.path.join(SCOPE_NOTES_DIR, "notes.md")
CODE = os.path.join("src", "a.py")


def _write(root, rel, text="text\n"):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _git(root, *args):
    subprocess.run(
        ["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args], check=True, capture_output=True
    )


class PromptLeadsTest(unittest.TestCase):
    def setUp(self):
        self.root = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        _write(self.root, CODE, "def f():\n    return 1\n")
        _write(self.root, "README.md", "# Project\n")
        _write(self.root, PROMPT, "batch goal\n")
        _write(self.root, OTHER_NOTE, "a note\n")

    def test_prompt_note_path_is_only_a_prompt_file_in_the_notes_folder(self):
        self.assertTrue(is_prompt_note_path(PROMPT))
        self.assertFalse(is_prompt_note_path(""))
        self.assertFalse(is_prompt_note_path(OTHER_NOTE))
        self.assertFalse(is_prompt_note_path(CODE))
        self.assertFalse(is_prompt_note_path(os.path.join(SCOPE_NOTES_DIR, "sub", "f-prompt.md")))

    def test_source_files_skips_prompt_note_and_keeps_other_notes(self):
        got = set(source_files(self.root))
        self.assertIn(OTHER_NOTE, got)
        self.assertIn(CODE, got)
        self.assertNotIn(PROMPT, got)

    def test_listed_files_offers_no_prompt_note_when_notes_folder_is_not_ignored(self):
        subprocess.run(["git", "init", "-q", self.root], check=True, capture_output=True)
        got = _listed_files(self.root, {"ignore": []})
        self.assertIn(OTHER_NOTE, got)
        self.assertIn(CODE, got)
        self.assertNotIn(PROMPT, got)

    def test_seed_leads_drops_prompt_note_from_named_and_co_changed_files(self):
        subprocess.run(["git", "init", "-q", self.root], check=True, capture_output=True)
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", "first")
        with mock.patch.object(plan_context, "lp", autospec=True, return_value=""):
            out = plan_context.seed_leads({"proj": self.root}, f"change {CODE} and {PROMPT}")
        self.assertIn(f"named in the request: {CODE}", out)
        self.assertIn(OTHER_NOTE, out)
        self.assertNotIn("f-prompt.md", out)

    def test_explore_digest_drops_prompt_note_from_explorer_answer(self):
        answer = [
            (os.path.basename(self.root), PROMPT, "batch goal", "doc"),
            (os.path.basename(self.root), "README.md", "project title", "doc"),
        ]
        with mock.patch("localmodel.explore.explore", autospec=True, return_value=answer):
            lines = plan_context._explore_digest(self.root, [self.root], "change the readme")
        self.assertIsNotNone(lines)
        text = "\n".join(lines)
        self.assertIn("README.md", text)
        self.assertNotIn("f-prompt.md", text)

    def test_find_hits_drop_prompt_note_lines_and_files(self):
        hit_lines = f"{PROMPT}:1-3  doc\n{CODE}:1-2  code"
        with mock.patch("search.lpcall.lp", autospec=True, return_value=hit_lines):
            found, files = context_fallback._find_hits(self.root, "change the code")
        self.assertEqual(found, [f"{CODE}:1-2  code"])
        self.assertEqual(files, [CODE])

    def test_haiku_fill_outlines_no_prompt_note_named_or_found(self):
        goal = f"fix {CODE} and {PROMPT}"
        hit_lines = f"{PROMPT}:1-3  doc\n{CODE}:1-2  code"
        with (
            mock.patch("search.lpcall.lp", autospec=True, return_value=hit_lines),
            mock.patch("search.leadparts.outline_lines", autospec=True, return_value=[]) as outline,
            mock.patch("search.leadparts.symbol_lines", autospec=True, return_value=[]),
            mock.patch("pipeline.context_fallback.haiku_answer", autospec=True, return_value="a lead") as haiku,
        ):
            out = context_fallback.context_fallback(None, None, self.root, goal)
        self.assertIn("a lead", out)
        outlined = outline.call_args.args[1]
        self.assertEqual(outlined, [CODE])
        lp_section = haiku.call_args.args[3].split("\n\nLP:\n", 1)[1]
        self.assertNotIn("f-prompt.md", lp_section)


if __name__ == "__main__":
    unittest.main()
