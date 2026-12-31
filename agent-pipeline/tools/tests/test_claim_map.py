"""The claim map of a dev report: each claim of the Done line names a test that is there and that the task's test run covers."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claim_map
from pipeline.report_marks import status_fence
from tests.support.tmpdirs import tracked_mkdtemp

BRIEF = "# task-1: x\nTest: runner tests/test_named.py\nDone: C1 adds a row. C2: refuses a bad row; C3 docs say so\n"


class ClaimMapTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tracked_mkdtemp())
        for path, text in {
            "tests/test_new.py": "def test_adds_row():\n    pass\nclass Rows:\n    def test_refuses(self): pass\n",
            "ui/row.test.ts": 'it("shows one line per row", () => {})\n',
            "tests/test_named.py": "def test_old(): pass\n",
            "tests/test_other.py": "def test_other(): pass\n",
        }.items():
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text(text, encoding="utf-8")

    def _problems(self, answer, brief=BRIEF):
        runs = claim_map.RunCover(str(self.root), ["tests/test_new.py", "ui/row.test.ts"], brief)
        return claim_map.problems(["C1"], {"C1": answer}, runs)

    def test_the_claims_come_from_the_done_line_without_the_lead_verified_ones(self):
        self.assertEqual(claim_map.labels(BRIEF), ["C1", "C2", "C3"])
        self.assertEqual(claim_map.labels("Done: C1: a\nDone: C2: b lead-verified\n"), ["C1"])
        self.assertEqual(claim_map.labels("Goal: C9\nDone: the file is there\n"), [])

    def test_an_open_claim_is_named(self):
        (message,) = claim_map.problems(["C1", "C2", "C3"], {"C2": "no test: a rename"}, None)
        self.assertIn("no answer for claim C1, C3:", message)

    def test_a_test_that_is_there_and_runs_is_taken(self):
        for answer in (
            "tests/test_new.py::test_adds_row",
            "tests/test_new.py::Rows::test_refuses[empty]",
            "ui/row.test.ts::shows one line per row",
            "./tests/test_named.py::test_old",
            ["tests/test_new.py::test_adds_row", "No test: the second half is a docs line"],
        ):
            with self.subTest(answer=answer):
                self.assertEqual(self._problems(answer), [])

    def test_a_wrong_answer_is_refused_with_the_claim_and_the_reason(self):
        for answer, reason in (
            ("tests/test_gone.py::test_x", "there is no test file tests/test_gone.py"),
            ("../tests/test_new.py::test_adds_row", "there is no test file"),
            ("tests/test_new.py::test_adds_rows", 'tests/test_new.py holds no "test_adds_rows"'),
            ("tests/test_new.py", "names no test"),
            ("no test:", "needs its reason"),
            ("tests/test_other.py::test_other", "no test run of this task covers tests/test_other.py"),
            (["tests/test_new.py::test_adds_row", "tests/test_gone.py::x"], "there is no test file"),
        ):
            with self.subTest(answer=answer):
                (message,) = self._problems(answer)
                self.assertRegex(message, "^claim C1: ")
                self.assertIn(reason, message)

    def test_a_test_line_or_an_affected_file_makes_an_unchanged_test_count(self):
        answer = "tests/test_other.py::test_other"
        for line in ("Test: runner tests", "Test: lint && runner -q tests/test_other.py", "Affected tests: `tests/test_other.py`"):
            with self.subTest(line=line):
                self.assertEqual(self._problems(answer, f"{line}\nTest: runner tests/test_named.py\nDone: C1 x\n"), [])

    def test_a_later_report_replaces_an_answer_and_keeps_the_others(self):
        old = status_fence({"verdict": "DONE", "claims": {"C1": "a::b", "C2": "c::d"}})
        new = status_fence({"verdict": "DONE", "claims": {"C1": "e::f"}})
        self.assertEqual(claim_map.merged([old, "no block", new]), {"C1": "e::f", "C2": "c::d"})

    def test_both_briefs_name_the_claims_and_a_task_without_claims_adds_nothing(self):
        self.assertIn("(C1, C2, C3)", claim_map.dev_note(BRIEF))
        self.assertIn("C1: a::b and c::d; C3: no test: docs", claim_map.review_note(BRIEF, {"C1": ["a::b", "c::d"], "C3": "no test: docs"}))
        self.assertEqual((claim_map.dev_note("Done: x\n"), claim_map.review_note(BRIEF, {})), ("", ""))


if __name__ == "__main__":
    unittest.main()
