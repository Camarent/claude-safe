"""plan_done_generated.check: a Done that names a generated-list path (API exports, knip baseline, pinned lists) warns when Predicted paths lack it; a predicted or unlisted path is silent."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_done_generated
from pipeline.configuration import GENERATED_WARN_PREFIX
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"  # one task id for every case; asserts use TID, not a literal
LISTED = "docs/api-exports.json"  # matches a GENERATED_LIST_GLOBS entry
PREDICTED_SRC = "src/app.py"  # a plain repo file the task edits
UNLISTED = "src/other.py"  # a plain repo file no generated list names
DOTTED_LISTED = "api-exports.json"  # a dotted bare name (no slash) matching the *api-exports* GENERATED_LIST_GLOBS entry
KNIP_BASELINE = "tools/knip-baseline.json"  # matches the *knip*baseline*.json GENERATED_LIST_GLOBS entry


class DoneGeneratedCheck(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()

    def check(self, predicted, done):
        text = f"Predicted paths: {', '.join(predicted)}\nDone: {done}\n"
        Path(self.d, TID + ".md").write_text(text, encoding="utf-8")
        return plan_done_generated.check(self.d, TID)

    def test_done_naming_a_listed_path_not_predicted_warns(self):
        out = self.check([PREDICTED_SRC], f"`{LISTED}` lists the new export")
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith(GENERATED_WARN_PREFIX))
        self.assertIn(LISTED, out[0])
        self.assertIn(TID, out[0])

    def test_done_naming_a_knip_baseline_not_predicted_warns(self):
        out = self.check([PREDICTED_SRC], f"`{KNIP_BASELINE}` gains the new entry")
        self.assertEqual(len(out), 1)
        self.assertIn(KNIP_BASELINE, out[0])

    def test_done_naming_a_listed_path_that_is_predicted_is_silent(self):
        self.assertEqual(self.check([LISTED], f"`{LISTED}` lists the new export"), [])

    def test_done_naming_an_unlisted_path_is_silent(self):
        self.assertEqual(self.check([PREDICTED_SRC], f"`{UNLISTED}` gains a test"), [])

    def test_done_naming_a_dotted_bare_listed_name_warns(self):
        out = self.check([PREDICTED_SRC], f"`{DOTTED_LISTED}` gains the new export")
        self.assertEqual(len(out), 1)
        self.assertIn(DOTTED_LISTED, out[0])

    def test_done_with_a_capitalised_prose_dotted_word_is_silent(self):
        self.assertEqual(self.check([PREDICTED_SRC], "Node.js gains the new export"), [])

    def test_done_line_inside_a_fenced_block_still_warns(self):
        # Pins the generated rule's raw read: a `Done:` line in a code sample is still judged, as before the done_tokens share.
        text = f"Predicted paths: {PREDICTED_SRC}\n```\nDone: `{LISTED}` gains the new export\n```\n"
        Path(self.d, TID + ".md").write_text(text, encoding="utf-8")
        out = plan_done_generated.check(self.d, TID)
        self.assertEqual(len(out), 1)
        self.assertIn(LISTED, out[0])

    def test_done_without_a_path_is_silent(self):
        self.assertEqual(self.check([PREDICTED_SRC], "the suite passes"), [])


if __name__ == "__main__":
    unittest.main()
