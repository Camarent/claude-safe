"""plan_check_test_lines.check_test_lines: a Done: path word resolves to the Predicted paths. A full path must equal a listed path; a unique basename (or the `STEM.symbol` form of a listed file) is clean; a basename of two listed paths lists both; a word that names no listed file is still an error (decoy)."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_test_lines
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-4"


class DonePathRuleTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.d = tracked_mkdtemp()

    def task(self, predicted, done):
        body = f"Predicted paths: {predicted}\nDone: {done}\n"
        Path(self.d, TID + ".md").write_text(body, encoding="utf-8")
        return plan_check_test_lines.check_test_lines(self.d, TID, self.repo)

    def test_full_path_matching_listed_path_is_clean(self):
        # auto-fixer: the Done line names the full path the task lists
        self.assertEqual(self.task("agent-pipeline/tools/pipeline/fixer.py", "agent-pipeline/tools/pipeline/fixer.py passes."), [])

    def test_full_path_differing_from_listed_path_is_error(self):
        probs = self.task("src/a/cardHost.tsx", "src/b/cardHost.tsx is edited.")
        self.assertEqual(probs, [f"done-path: {TID}: Done names src/b/cardHost.tsx but Predicted paths does not list it"])

    def test_unique_basename_of_longer_listed_path_is_clean(self):
        # ui-gaps-3 phase 01: cardHost.tsx named by basename, listed under a longer path
        self.assertEqual(self.task("app/web/src/components/exam/cardHost.tsx", "cardHost.tsx gains a prop."), [])

    def test_symbol_form_of_listed_file_is_clean(self):
        # ui-gaps-3 phase 01: EXAM_MODE_TEXT.unreadableText names a symbol of the listed file EXAM_MODE_TEXT.ts
        self.assertEqual(self.task("app/web/src/i18n/EXAM_MODE_TEXT.ts", "EXAM_MODE_TEXT.unreadableText is added."), [])

    def test_basename_of_two_listed_paths_lists_both(self):
        probs = self.task("a/cardHost.tsx, b/cardHost.tsx", "cardHost.tsx gains a prop.")
        self.assertEqual(
            probs, [f"done-path: {TID}: Done names cardHost.tsx, a basename of 2 Predicted paths (a/cardHost.tsx, b/cardHost.tsx): give the full path"]
        )

    def test_decoy_basename_matching_no_listed_path_is_error(self):
        probs = self.task("src/widget.py", "other.py gains a helper.")
        self.assertEqual(probs, [f"done-path: {TID}: Done names other.py but Predicted paths does not list it"])

    def test_decoy_extension_of_listed_stem_is_error(self):
        # cardHost.tsx names a file; the listed file is cardHost.ts, so its stem is no match for a .tsx file
        probs = self.task("src/cardHost.ts", "cardHost.tsx gains a prop.")
        self.assertEqual(probs, [f"done-path: {TID}: Done names cardHost.tsx but Predicted paths does not list it"])

    def test_decoy_symbol_of_unlisted_file_is_error(self):
        probs = self.task("app/web/src/i18n/EXAM_MODE_TEXT.ts", "OTHER_TEXT.unreadableText is added.")
        self.assertEqual(probs, [f"done-path: {TID}: Done names OTHER_TEXT.unreadableText but Predicted paths does not list it"])


if __name__ == "__main__":
    unittest.main()
