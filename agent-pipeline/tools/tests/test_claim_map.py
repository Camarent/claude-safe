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
            "tests/test_new.py": "def test_adds_row():\n    pass\ndef test_longer_name(): pass\nclass Rows:\n    def test_refuses(self): pass\n",
            "ui/row.test.ts": 'it("shows one line per row", () => {})\nit.each(rows)("adds %i to $total", f)\nit.each(rows)("%s", f)\n',
            "sum_test.go": 'func TestSum(t *testing.T) {\n\tt.Run("two items", f)\n}\n',
            "tests/test_named.py": "def test_old(): pass\n",
            "tests/test_other.py": "def test_other(): pass\n",
        }.items():
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text(text, encoding="utf-8")

    def _problems(self, answer, brief=BRIEF):
        runs = claim_map.RunCover(str(self.root), ["tests/test_new.py", "ui/row.test.ts", "sum_test.go"], brief)
        return claim_map.problems(["C1"], {"C1": answer}, runs)

    def test_the_claims_come_from_the_done_line_without_the_lead_verified_ones(self):
        self.assertEqual(claim_map.labels(BRIEF), ["C1", "C2", "C3"])
        self.assertEqual(claim_map.labels("Done: C1: a\nDone: C2: b lead-verified\n"), ["C1"])
        self.assertEqual(claim_map.labels("Goal: C9\nDone: the file is there\n"), [])

    def test_a_range_of_claims_names_each_of_them_in_the_task_and_in_an_answer(self):
        for text in ("C1-C4", "C1 - C4", "C1..C4", "C1\u2013C4"):
            with self.subTest(text=text):
                self.assertEqual(claim_map.labels(f"Done: {text} hold\n"), ["C1", "C2", "C3", "C4"])
        report = status_fence({"verdict": "DONE", "claims": {"C1-C2": "a::b", "C3": "c::d"}})
        self.assertEqual(claim_map.merged([report]), {"C1": "a::b", "C2": "a::b", "C3": "c::d"})

    def test_an_open_claim_is_named(self):
        (message,) = claim_map.problems(["C1", "C2", "C3"], {"C2": "no test: a rename"}, None)
        self.assertIn("no answer for claim C1, C3:", message)

    def test_a_test_that_is_there_and_runs_is_taken(self):
        for answer in (
            "tests/test_new.py::test_adds_row",
            "tests/test_new.py::Rows::test_refuses[empty]",
            "ui/row.test.ts::shows one line per row",
            "./tests/test_named.py::test_old",
            "ui/row.test.ts::rows > shows one line per row",
            "ui/row.test.ts::rows > adds 3 to 12.5",
            "tests/test_new.py::Rows::test_refuses[a::b/c]",
            "sum_test.go::TestSum/two_items",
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
            ("tests/test_new.py::test_longer", 'holds no "test_longer"'),
            ("ui/row.test.ts::rows > drops a row", 'holds no "rows > drops a row"'),
            ("no test:", "needs its reason"),
            ("no test: n/a", "needs its reason"),
            ("no test: None.", "needs its reason"),
            ("no test: -", "needs its reason"),
            ("no test: TBD", "needs its reason"),
            ("tests/test_other.py::test_other", "no test run of this task covers tests/test_other.py"),
            (["tests/test_new.py::test_adds_row", "tests/test_gone.py::x"], "there is no test file"),
        ):
            with self.subTest(answer=answer):
                (message,) = self._problems(answer)
                self.assertRegex(message, "^claim C1: ")
                self.assertIn(reason, message)

    def test_a_test_line_or_an_affected_file_makes_an_unchanged_test_count(self):
        answer = "tests/test_other.py::test_other"
        for line in (
            "Test: lint && runner -q tests/test_other.py",
            "Affected tests: `tests/test_other.py`",
            "Test: queue -- bash -c 'cd ui && runner run a.test.ts tests/test_other.py; lint'",
            "Test: queue -- bash -c 'cd ui && runner run tests/test_other.py; lint'",
            "Test: sh -c \"bash -c 'runner ../tests/test_other.py'\"",
        ):
            with self.subTest(line=line):
                self.assertEqual(self._problems(answer, f"{line}\nTest: runner tests/test_named.py\nDone: C1 x\n"), [])

    def test_a_command_without_a_test_file_covers_nothing_beside_one_that_names_files(self):
        answer = "tests/test_other.py::test_other"
        (message,) = self._problems(answer, "Test: build all && runner tests/test_named.py\nTest: lint\nDone: C1 x\n")
        self.assertIn("no test run of this task covers tests/test_other.py", message)

    def test_test_lines_that_name_no_file_refuse_nothing_and_the_reviewer_hears_it(self):
        brief = "Test: runner tests\nDone: C1 x\n"
        answer = "tests/test_other.py::test_other"
        self.assertEqual(self._problems(answer, brief), [])
        note = claim_map.review_note(brief, {"C1": answer})
        self.assertIn("was not checked: no Test line names a file", note)
        self.assertNotIn("a run of this task covers its file", note)
        self.assertIn("a run of this task covers its file", claim_map.review_note(BRIEF, {"C1": answer}))

    def test_a_test_named_for_several_claims_is_marked_for_the_reviewer(self):
        note = claim_map.review_note(BRIEF, {"C1": "a::b", "C2": ["c::d", "a::b"], "C3": "no test: docs"})
        self.assertIn("C1: a::b (also named for C2); C2: c::d and a::b (also named for C1); C3: no test: docs.", note)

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
