"""task_text Covers header: the header decides the e2e fact when it is valid; the Done prose is read only when it is absent or invalid."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import task_text

E2E_PROSE = "Done: C1: the end-to-end checkout flow runs in a browser against the running server and passes"
UNIT_PROSE = "Done: C1: the helper returns the right value; proven by test_helper.py"


def _task(*header_and_done: str) -> str:
    return "# task-1: Example\n" + "\n".join(header_and_done) + "\nGoal: check the flow\nTest: cs-qrun -- pytest x.py\n"


class CoversGivesSetTest(unittest.TestCase):
    def test_header_names_values_as_set(self):
        self.assertEqual(task_text.covers(_task("Covers: e2e, mock")), {"e2e", "mock"})

    def test_none_alone_gives_empty_set(self):
        self.assertEqual(task_text.covers(_task("Covers: none")), set())

    def test_absent_header_gives_none(self):
        self.assertIsNone(task_text.covers(_task(UNIT_PROSE)))

    def test_empty_value_gives_none(self):
        self.assertIsNone(task_text.covers(_task("Covers:")))

    def test_unknown_value_gives_none(self):
        self.assertIsNone(task_text.covers(_task("Covers: e2e, bogus")))

    def test_none_mixed_with_value_gives_none(self):
        self.assertIsNone(task_text.covers(_task("Covers: none, e2e")))

    def test_fenced_header_is_ignored(self):
        text = _task("```", "Covers: none", "```", E2E_PROSE)
        self.assertIsNone(task_text.covers(text))


class DeclaredTest(unittest.TestCase):
    def test_true_when_header_names_value(self):
        self.assertTrue(task_text.declared(_task("Covers: e2e"), "e2e"))

    def test_false_when_header_names_other_values(self):
        self.assertFalse(task_text.declared(_task("Covers: mock"), "e2e"))

    def test_none_when_header_absent(self):
        self.assertIsNone(task_text.declared(_task(UNIT_PROSE), "e2e"))


class E2eTaskTest(unittest.TestCase):
    def test_header_e2e_wins_over_other_prose(self):
        self.assertTrue(task_text.e2e_task(_task("Covers: e2e, mock", UNIT_PROSE)))

    def test_header_none_wins_over_e2e_prose(self):
        self.assertFalse(task_text.e2e_task(_task("Covers: none", E2E_PROSE)))

    def test_absent_header_reads_done_prose(self):
        self.assertTrue(task_text.e2e_task(_task(E2E_PROSE)))
        self.assertFalse(task_text.e2e_task(_task(UNIT_PROSE)))

    def test_unknown_value_reads_done_prose(self):
        self.assertTrue(task_text.e2e_task(_task("Covers: e2e, bogus", E2E_PROSE)))
        self.assertFalse(task_text.e2e_task(_task("Covers: bogus", UNIT_PROSE)))

    def test_fenced_header_is_ignored(self):
        self.assertTrue(task_text.e2e_task(_task("```", "Covers: none", "```", E2E_PROSE)))


class HasE2eTaskTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stage = tmp.name

    def _write(self, tid: str, text: str) -> None:
        with open(os.path.join(self.stage, tid + ".md"), "w", encoding="utf-8") as handle:
            handle.write(text)

    def test_header_task_in_later_wave_counts(self):
        self._write("task-1", _task(UNIT_PROSE))
        self._write("task-2", _task("Covers: e2e"))
        ents = [{"id": "task-1", "wave": 1}, {"id": "task-2", "wave": 2}]
        self.assertTrue(task_text.has_e2e_task(self.stage, ents))

    def test_prose_task_with_retry_addendum_counts(self):
        self._write("task-1", _task(UNIT_PROSE, "## ADDENDUM", E2E_PROSE))
        ents = [{"id": "task-1", "wave": 1}]
        self.assertTrue(task_text.has_e2e_task(self.stage, ents))

    def test_audit_fix_task_never_counts_when_skipped(self):
        self._write("task-1", _task("Audit-fix: yes", "Covers: e2e"))
        ents = [{"id": "task-1", "wave": 1}]
        self.assertFalse(task_text.has_e2e_task(self.stage, ents, skip_fix=True))


if __name__ == "__main__":
    unittest.main()
