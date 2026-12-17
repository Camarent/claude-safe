"""Row-count MANUAL items: an `eyes:` line naming one file and its row count is decided by the script, never by the reviewer; the other eyes lines still go to the reviewer."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import acceptance
from pipeline.configuration import ACCEPTANCE_FILE, DONE, FAIL, work_branch
from tests.support.acceptance import make_repo
from tests.support.gitrepo import git

CSV_THREE_ROWS = "id,name\n1,a\n2,b\n3,c\n"


def plan_with(*eyes):
    items = "\n".join(f"- eyes: {e}" for e in eyes)
    return f"# Plan: f\n\n## Acceptance checklist\n- cmd: `true` (exit 0)\n{items}\n\n## Phases\n"


def ok_runner(cmd, cwd, timeout):
    return 0, "ok"


def repo_with_files(plan, files):
    """A throwaway repo whose work branch `f` holds FILES (relative path -> text), committed on that branch only."""
    d = make_repo(plan)
    branch = work_branch({}, "f")
    base = git(d, "rev-parse", "--abbrev-ref", "HEAD")
    git(d, "checkout", "-q", branch)
    for rel, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
        with open(os.path.join(d, rel), "w", encoding="utf-8") as f:
            f.write(text)
    git(d, "add", "-A", "--", *files)
    git(d, "commit", "-qm", "data")
    git(d, "checkout", "-q", base)
    return d


def run_with_reviewer(d, reply="MANUAL 1: PASS - reviewed"):
    briefs = []

    def reviewer(brief):
        briefs.append(brief)
        return reply

    verdict, text = acceptance.run(d, "f", "f", ok_runner, reviewer)
    with open(os.path.join(d, ".work", "f", ACCEPTANCE_FILE), encoding="utf-8") as f:
        md = f.read()
    return verdict, text, md, briefs


class RowCountItemTest(unittest.TestCase):
    def test_exact_row_count_is_pass_by_script_and_reviewer_is_not_called(self):
        d = repo_with_files(plan_with("`data/t.csv` has 3 rows"), {"data/t.csv": CSV_THREE_ROWS})
        verdict, _text, md, briefs = run_with_reviewer(d)
        self.assertEqual(verdict, DONE)
        self.assertEqual(briefs, [])
        self.assertIn("- MANUAL 1: PASS: `data/t.csv` has 3 rows", md)
        self.assertIn("3 data rows in `data/t.csv`", md)

    def test_at_least_count_met_is_pass_by_script_with_the_counted_rows(self):
        d = repo_with_files(plan_with("`data/t.csv` has at least 2 rows"), {"data/t.csv": CSV_THREE_ROWS})
        verdict, _text, md, briefs = run_with_reviewer(d)
        self.assertEqual(verdict, DONE)
        self.assertEqual(briefs, [])
        self.assertIn("- MANUAL 1: PASS: `data/t.csv` has at least 2 rows", md)
        self.assertIn("3 data rows in `data/t.csv`", md)

    def test_markdown_table_without_outer_pipes_is_counted_by_script(self):
        table = "a | b\n--|--\n1 | 2\n3 | 4\n5 | 6\n"
        d = repo_with_files(plan_with("`docs/t.md` has 3 rows"), {"docs/t.md": table})
        verdict, _text, md, briefs = run_with_reviewer(d)
        self.assertEqual(verdict, DONE)
        self.assertEqual(briefs, [])
        self.assertIn("- MANUAL 1: PASS: `docs/t.md` has 3 rows", md)
        self.assertIn("3 data rows in `docs/t.md`", md)

    def test_markdown_table_with_outer_pipes_is_counted_by_script(self):
        table = "| a | b |\n|---|:---:|\n| 1 | 2 |\n| 3 | 4 |\n\nprose after the table\n"
        d = repo_with_files(plan_with("`docs/t.md` has 3 rows"), {"docs/t.md": table})
        verdict, _text, md, briefs = run_with_reviewer(d)
        self.assertEqual(verdict, FAIL)
        self.assertEqual(briefs, [])
        self.assertIn("2 data rows in `docs/t.md`", md)

    def test_jsonl_lines_are_counted_by_script(self):
        jsonl = '{"id": 1}\n{"id": 2}\n\n'
        d = repo_with_files(plan_with("`data/t.jsonl` has 2 rows"), {"data/t.jsonl": jsonl})
        verdict, _text, md, briefs = run_with_reviewer(d)
        self.assertEqual(verdict, DONE)
        self.assertEqual(briefs, [])
        self.assertIn("- MANUAL 1: PASS: `data/t.jsonl` has 2 rows", md)
        self.assertIn("2 data rows in `data/t.jsonl`", md)

    def test_a_row_count_with_thousands_of_digits_is_not_a_row_check(self):
        huge = "9" * 5000
        d = repo_with_files(plan_with(f"`data/t.csv` has {huge} rows"), {"data/t.csv": CSV_THREE_ROWS})
        _verdict, _text, _md, briefs = run_with_reviewer(d)
        self.assertEqual(len(briefs), 1)

    def test_at_least_twelve_rows_is_still_a_row_check(self):
        d = repo_with_files(plan_with("`data/t.csv` has at least 12 rows"), {"data/t.csv": CSV_THREE_ROWS})
        verdict, _text, md, briefs = run_with_reviewer(d)
        self.assertEqual(verdict, FAIL)
        self.assertEqual(briefs, [])
        self.assertIn("3 data rows in `data/t.csv`", md)

    def test_at_least_count_short_of_the_rows_is_fail_by_script(self):
        d = repo_with_files(plan_with("`data/t.csv` has at least 5 rows"), {"data/t.csv": CSV_THREE_ROWS})
        verdict, _text, md, briefs = run_with_reviewer(d)
        self.assertEqual(verdict, FAIL)
        self.assertEqual(briefs, [])
        self.assertIn("- MANUAL 1: FAIL: `data/t.csv` has at least 5 rows", md)

    def test_missing_file_is_fail_by_script(self):
        d = repo_with_files(plan_with("`data/none.csv` has 2 rows"), {"data/t.csv": CSV_THREE_ROWS})
        verdict, _text, md, briefs = run_with_reviewer(d)
        self.assertEqual(verdict, FAIL)
        self.assertEqual(briefs, [])
        self.assertIn("- MANUAL 1: FAIL: `data/none.csv` has 2 rows", md)

    def test_path_leaving_the_worktree_is_fail_and_not_read(self):
        d = repo_with_files(plan_with("`../outside.csv` has 1 rows"), {"data/t.csv": CSV_THREE_ROWS})
        verdict, _text, md, briefs = run_with_reviewer(d)
        self.assertEqual(verdict, FAIL)
        self.assertEqual(briefs, [])
        self.assertIn("- MANUAL 1: FAIL: `../outside.csv` has 1 rows", md)

    def test_existing_file_outside_the_worktree_is_not_read(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        outside = os.path.join(tmp.name, "outside.csv")
        with open(outside, "w", encoding="utf-8") as f:
            f.write("id\n1\n")
        d = repo_with_files(plan_with("`link.csv` has 1 rows"), {"data/t.csv": CSV_THREE_ROWS})
        branch = work_branch({}, "f")
        base = git(d, "rev-parse", "--abbrev-ref", "HEAD")
        git(d, "checkout", "-q", branch)
        os.symlink(outside, os.path.join(d, "link.csv"))
        git(d, "add", "--", "link.csv")
        git(d, "commit", "-qm", "link")
        git(d, "checkout", "-q", base)
        verdict, _text, md, briefs = run_with_reviewer(d)
        self.assertEqual(verdict, FAIL)
        self.assertEqual(briefs, [])
        self.assertIn("`link.csv` leaves the worktree, not read", md)

    def test_csv_the_parser_rejects_is_fail_by_script(self):
        huge = "id\n" + "x" * 200_000 + "\n"
        d = repo_with_files(plan_with("`data/big.csv` has 1 rows"), {"data/big.csv": huge})
        verdict, _text, md, briefs = run_with_reviewer(d)
        self.assertEqual(verdict, FAIL)
        self.assertEqual(briefs, [])
        self.assertIn("`data/big.csv` cannot be read as CSV, rows not counted", md)


class DecoyItemTest(unittest.TestCase):
    def test_backticked_token_that_is_no_data_file_goes_to_the_reviewer_unchanged(self):
        d = repo_with_files(plan_with("`users` has 3 rows"), {"data/t.csv": CSV_THREE_ROWS})
        verdict, _text, _md, briefs = run_with_reviewer(d, "MANUAL 1: PASS - seen")
        self.assertEqual(verdict, DONE)
        self.assertEqual(len(briefs), 1)
        self.assertIn("1. `users` has 3 rows", briefs[0])

    def test_prose_mentioning_rows_goes_to_the_reviewer_unchanged(self):
        d = repo_with_files(plan_with("the export has many rows"), {"data/t.csv": CSV_THREE_ROWS})
        verdict, _text, _md, briefs = run_with_reviewer(d, "MANUAL 1: PASS - seen")
        self.assertEqual(verdict, DONE)
        self.assertEqual(len(briefs), 1)
        self.assertIn("1. the export has many rows", briefs[0])

    def test_item_naming_two_files_goes_to_the_reviewer_unchanged(self):
        d = repo_with_files(plan_with("`data/t.csv` and `data/u.csv` has 3 rows"), {"data/t.csv": CSV_THREE_ROWS})
        verdict, _text, _md, briefs = run_with_reviewer(d, "MANUAL 1: PASS - seen")
        self.assertEqual(verdict, DONE)
        self.assertEqual(len(briefs), 1)
        self.assertIn("1. `data/t.csv` and `data/u.csv` has 3 rows", briefs[0])


if __name__ == "__main__":
    unittest.main()
