"""ptest's db-fixture notice: the test functions that take a db parameter (ptest_db.db_fixture_tests) are listed, and main prints one notice line for them."""

import contextlib
import io
import os
import sys
import unittest
from pathlib import Path

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)  # ptest runs this file alone: the tools dir is not on the path
import ptest
import ptest_db
from tests.support.tmpdirs import tracked_mkdtemp

DB_TEST_FILE = "test_a.py"
DB_TEST = f"{DB_TEST_FILE}::test_with_db"
SOURCE = "def test_with_db(db):\n    pass\n\n\ndef test_plain():\n    pass\n\n\ndef helper(db):\n    pass\n"


def make_tests_dir(source):
    """A tests dir holding DB_TEST_FILE with `source`; -> its path (removed by tracked_mkdtemp)."""
    d = tracked_mkdtemp()
    Path(d, DB_TEST_FILE).write_text(source, encoding="utf-8")
    return d


class TestDbFixtureTests(unittest.TestCase):
    def test_lists_only_the_test_with_a_db_parameter(self):
        self.assertEqual(ptest_db.db_fixture_tests(make_tests_dir(SOURCE)), [DB_TEST])

    def test_non_test_helper_taking_db_is_not_listed(self):
        self.assertEqual(ptest_db.db_fixture_tests(make_tests_dir("def helper(db):\n    pass\n")), [])

    def test_no_db_test_gives_no_notice(self):
        d = make_tests_dir("def test_plain():\n    pass\n")
        self.assertEqual(ptest.db_fixture_notice(d, d), "")


class TestDbFixtureNotice(unittest.TestCase):
    def test_main_prints_one_notice_line_naming_the_test(self):
        d = make_tests_dir(SOURCE)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ptest.main(["--dir", d, DB_TEST_FILE])
        notices = [ln for ln in out.getvalue().splitlines() if "db-fixture" in ln]
        self.assertEqual(len(notices), 1)
        self.assertIn(DB_TEST, notices[0])
        self.assertIn(DB_TEST_FILE, notices[0])

    def test_notice_text_comes_from_the_project_file(self):
        d = make_tests_dir(SOURCE)
        Path(d, "pipeline.json").write_text('{"db_fixture_notice": "{count} left: make db {files}"}', encoding="utf-8")
        self.assertEqual(ptest.db_fixture_notice(d, d), f"1 left: make db {DB_TEST_FILE}")

    def test_a_notice_that_cannot_be_built_says_why(self):
        for text in ("{broken", '{"db_fixture_notice": "{nope}"}', '{"db_fixture_notice": "{"}', '{"db_fixture_notice": "{}"}', '{"db_fixture_notice": 5}'):
            with self.subTest(text):
                d = make_tests_dir(SOURCE)
                Path(d, "pipeline.json").write_text(text, encoding="utf-8")
                self.assertIn("ptest: no db-fixture notice", ptest.db_fixture_notice(d, d))

    def test_a_broken_project_file_keeps_a_green_run_green(self):
        d = make_tests_dir("import unittest\n\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n\n\n" + SOURCE)
        Path(d, "pipeline.json").write_text("{broken", encoding="utf-8")
        out = io.StringIO()
        with contextlib.chdir(d), contextlib.redirect_stdout(out):
            rc = ptest.main(["--dir", d, DB_TEST_FILE])
        self.assertFalse(rc, out.getvalue())
        self.assertIn("ptest: no db-fixture notice", out.getvalue())


if __name__ == "__main__":
    unittest.main()
