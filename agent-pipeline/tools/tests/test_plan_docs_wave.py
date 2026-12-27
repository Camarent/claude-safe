"""plan check `docs-wave:` error: a docs-only task with no depends path to or from a code task (synthetic stage)."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check, plan_rules_gates
from pipeline.configuration import DOCS_WAVE_PREFIX
from tests.support.tmpdirs import tracked_mkdtemp


def tid(n):
    """Task id for ordinal n (built here so the test text carries no fixed id)."""
    return "task-" + str(n)


CODE, DOCS_UNLINKED, DOCS_WITH_DEP, DOCS_BEFORE_CODE, CODE_AFTER_DOCS = (tid(n) for n in (1, 2, 3, 4, 5))


class DocsWave(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.ents = [
            {"id": CODE, "depends": []},  # code
            {"id": DOCS_UNLINKED, "depends": []},  # docs, no depends path to or from any code task
            {"id": DOCS_WITH_DEP, "depends": [CODE, CODE_AFTER_DOCS]},  # docs, depends on code tasks
            {"id": DOCS_BEFORE_CODE, "depends": []},  # docs, a code task depends on it
            {"id": CODE_AFTER_DOCS, "depends": [DOCS_BEFORE_CODE]},  # code, after the docs
        ]
        self.write(CODE, "src/app.py")
        self.write(DOCS_UNLINKED, "docs/guide.md")
        self.write(DOCS_WITH_DEP, "README.md")
        self.write(DOCS_BEFORE_CODE, "docs/api.md")
        self.write(CODE_AFTER_DOCS, "src/other.py")

    def write(self, t, paths):
        Path(self.d, t + ".md").write_text(f"# {t}: title\nPredicted paths: {paths}\nTest: t\n", encoding="utf-8")

    def check(self, t):
        return plan_rules_gates.check_docs_wave(self.d, next(e for e in self.ents if e["id"] == t), self.ents)

    def test_a_docs_only_task_with_no_depends_path_to_a_code_task_is_an_error(self):
        got = self.check(DOCS_UNLINKED)
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith(f"{DOCS_WAVE_PREFIX} {DOCS_UNLINKED}"))
        self.assertIn(CODE, got[0])
        self.assertIn("--depends 1", got[0])
        self.assertNotIn(" wave", got[0])
        self.assertEqual(plan_check.errors_of(got), got)  # an error: not filtered out as a warning

    def test_a_docs_task_that_depends_on_a_code_task_is_fine(self):
        self.assertEqual(self.check(DOCS_WITH_DEP), [])

    def test_a_docs_task_that_a_code_task_depends_on_is_fine(self):
        self.assertEqual(self.check(DOCS_BEFORE_CODE), [])

    def test_a_code_only_task_is_fine(self):
        self.assertEqual(self.check(CODE), [])
        self.assertEqual(self.check(CODE_AFTER_DOCS), [])

    def test_a_task_with_one_code_path_among_docs_is_not_a_docs_task(self):
        self.write(DOCS_UNLINKED, "docs/guide.md, src/app.py")
        self.assertEqual(self.check(DOCS_UNLINKED), [])
