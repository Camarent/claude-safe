"""plan_affected_set: a Predicted path with a markup suffix also lists each test file that names it and holds a snapshot marker."""

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_affected_set
from pipeline.configuration.pipeline_src import PIPELINE_SRC_DIR
from tests.support.tmpdirs import tracked_mkdtemp

MARKUP = "web/templates/card.html"
PY = "agent-pipeline/tools/pipeline/plan_widget.py"
IMPORTER = "from pipeline import plan_widget\n"
SNAPSHOT_CARD = "test('card', () => {\n  expect(render('card.html')).toMatchSnapshot();\n});\n"
SNAPSHOT_NAV = "test('nav', () => {\n  expect(render('nav.html')).toMatchSnapshot();\n});\n"
NAMES_CARD_NO_MARKER = "test('card text', () => {\n  expect(render('card.html')).toBe('<p>');\n});\n"
CHECK_CARD = "test('card', () => {\n  expect(render('card.html')).checkMarkup();\n});\n"


class MarkupSnapshotTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.tests = Path(self.repo, PIPELINE_SRC_DIR, "tools", "tests")
        self.tests.mkdir(parents=True)
        Path(self.tests, "card.spec.js").write_text(SNAPSHOT_CARD, encoding="utf-8")
        Path(self.tests, "nav.spec.js").write_text(SNAPSHOT_NAV, encoding="utf-8")
        Path(self.tests, "card.test.js").write_text(NAMES_CARD_NO_MARKER, encoding="utf-8")

    def test_markup_path_lists_the_snapshot_test_that_names_it(self):
        self.assertEqual(plan_affected_set.expected_tests(self.repo, [MARKUP]), ["card.spec.js"])

    def test_decoys_are_not_listed(self):
        listed = plan_affected_set.expected_tests(self.repo, [MARKUP])
        self.assertNotIn("nav.spec.js", listed)
        self.assertNotIn("card.test.js", listed)

    def test_task_without_markup_path_gets_the_same_list_as_before(self):
        Path(self.tests, "test_widget.py").write_text(IMPORTER + "def test_plain():\n    assert True\n", encoding="utf-8")
        self.assertEqual(plan_affected_set.expected_tests(self.repo, [PY]), ["test_widget.py"])

    def test_project_markers_replace_the_default_markers(self):
        Path(self.tests, "test_card_check.js").write_text(CHECK_CARD, encoding="utf-8")
        Path(self.repo, "pipeline.json").write_text(json.dumps({"snapshot_markers": ["checkMarkup"]}), encoding="utf-8")
        self.assertEqual(plan_affected_set.expected_tests(self.repo, [MARKUP]), ["test_card_check.js"])


if __name__ == "__main__":
    unittest.main()
