"""`lp eval` on the synthetic shop project: recall and MRR of the product ranking, with and without the records of earlier tasks."""

import contextlib
import io
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from search import find_eval
from tests.support.search_repo import RECORDS_AT, SearchRepoCase


class FindEvalTest(SearchRepoCase):
    def test_the_ranking_finds_the_files_of_the_stored_tasks(self):
        score = find_eval.evaluate(self.shop["cases"], self.root)
        self.assertEqual((score.cases, score.files), (8, 10))  # the file that is not there yet is not counted
        self.assertGreaterEqual(score.recall(5), 0.9, score.line())
        self.assertGreaterEqual(score.mrr(), 0.85, score.line())

    def test_records_from_the_time_of_the_case_or_later_are_not_used(self):
        by_record_only = self.shop["cases"][6]
        for at, recall in ((RECORDS_AT + 1, 1.0), (RECORDS_AT, 0.0), (RECORDS_AT - 1, 0.0)):
            with self.subTest(at=at):
                self.assertEqual(find_eval.evaluate([{**by_record_only, "at": at}], self.root).recall(5), recall)
        undated = {k: v for k, v in by_record_only.items() if k != "at"}
        self.assertEqual(find_eval.evaluate([undated], self.root).recall(5), 0.0)

    def test_command_prints_one_line(self):
        cases = Path(self.root, "cases.json")
        cases.write_text(json.dumps([{**self.shop["cases"][0], "repo": ""}]), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            rc = find_eval.main(["--cases", str(cases)])
        self.assertEqual(rc, 0)
        self.assertRegex(out.getvalue(), r"^cases 1  files 2  recall@5 [\d.]+%  recall@10 [\d.]+%  MRR [\d.]+\n$")

    def test_no_case_with_an_existing_file_is_a_failure(self):
        cases = Path(self.root, "cases.json")
        cases.write_text('[{"q": "x", "files": ["gone.py"]}]', encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(find_eval.main(["--cases", str(cases), "--repos", self.root]), 1)

    def test_score(self):
        score = find_eval.Score()
        score.add(["a", "b", "c"], {"b"})
        score.add(["x"] * 6 + ["d"], {"d", "e"})
        self.assertEqual((score.recall(5), score.recall(10)), (1 / 3, 2 / 3))
        self.assertAlmostEqual(score.mrr(), (1 / 2 + 1 / 7) / 2)
        self.assertEqual((find_eval.Score().recall(5), find_eval.Score().mrr()), (0.0, 0.0))


class WithoutRecordsTest(SearchRepoCase):
    records = False

    def test_a_project_without_records_is_ranked_without_them(self):
        known_by_record_only = self.shop["cases"][6:7]
        self.assertEqual(find_eval.evaluate(known_by_record_only, self.root).recall(5), 0.0)
        self.assertGreaterEqual(find_eval.evaluate(self.shop["cases"][:6], self.root).recall(5), 0.9)
