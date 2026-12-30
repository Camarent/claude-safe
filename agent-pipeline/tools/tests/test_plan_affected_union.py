"""cs-plan task --affected adds to the computed importer tests; it never replaces them (plan_derive.affected_value)."""

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_derive
from pipeline.configuration.pipeline_src import PIPELINE_SRC_DIR
from tests.support.project import set_source_root
from tests.support.tmpdirs import tracked_mkdtemp

PREDICTED = "agent-pipeline/tools/pipeline/plan_widget.py"
IMPORTER = "from pipeline import plan_widget\n"
PLAIN = "def test_plain():\n    assert True\n"


class AffectedUnionTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        set_source_root(self.repo)
        tests = Path(self.repo, PIPELINE_SRC_DIR, "tools", "tests")
        tests.mkdir(parents=True)
        self.importers = [f"test_widget_{i:02d}.py" for i in range(3)]
        for name in self.importers:
            Path(tests, name).write_text(IMPORTER + PLAIN, encoding="utf-8")
        Path(tests, "test_other.py").write_text(PLAIN, encoding="utf-8")

    def value(self, affected):
        a = SimpleNamespace(affected=affected, dir=self.repo)
        return plan_derive.affected_value(a, [PREDICTED])

    def test_given_entry_is_kept_and_computed_tests_are_added(self):
        got = self.value("test_extra.py").split(",")
        self.assertEqual(got, ["test_extra.py", *self.importers])

    def test_none_with_computed_list_gives_the_computed_list(self):
        self.assertEqual(self.value("none").split(","), self.importers)

    def test_none_with_empty_computed_list_stays_none(self):
        a = SimpleNamespace(affected="none", dir=self.repo)
        self.assertEqual(plan_derive.affected_value(a, ["docs/notes.md"]), "none")

    def test_computed_test_already_listed_by_bare_name_is_not_repeated(self):
        got = self.value("tests/test_widget_00.py").split(",")
        self.assertEqual(got, ["tests/test_widget_00.py", "test_widget_01.py", "test_widget_02.py"])
        self.assertEqual(len(got), len({os.path.basename(x) for x in got}))


if __name__ == "__main__":
    unittest.main()
