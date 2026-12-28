"""ptest coverage: unreadable per-file data is dropped before the combine, the readable files are still reported, no CoverageWarning."""

import contextlib
import io
import os
import shutil
import sqlite3
import sys
import tempfile
import types
import unittest

from coverage import CoverageData

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import ptest_cov

MALFORMED = ".coverage.malformed"
EMPTY_SCHEMA = ".coverage.empty_schema"
GOOD = ".coverage.good"


def make_cov_dir(testcase, prefix="test-ptest-cov-"):
    """A scratch cov dir removed at the end of the test -> its path."""
    cov_dir = tempfile.mkdtemp(prefix=prefix)
    testcase.addCleanup(shutil.rmtree, cov_dir, True)
    return cov_dir


def write_good_file(cov_dir):
    """One readable data file holding lines of ptest_cov.py."""
    good = CoverageData(basename=os.path.join(cov_dir, GOOD))
    good.add_lines({ptest_cov.__file__: [1, 2, 3]})
    good.write()


def write_data_files(cov_dir):
    """One readable data file (lines of ptest_cov.py), one torn file, one SQLite file without coverage_schema."""
    write_good_file(cov_dir)
    with open(os.path.join(cov_dir, MALFORMED), "wb") as f:
        f.write(b"this is not a sqlite database\n" * 50)
    with contextlib.closing(sqlite3.connect(os.path.join(cov_dir, EMPTY_SCHEMA))) as con:
        con.execute("CREATE TABLE other (x INTEGER)")
        con.commit()


@contextlib.contextmanager
def captured_stdout_fd():
    """Capture fd 1 (the coverage subprocesses inherit it) and the Python-level print output -> a namespace whose
    text (fd 1) and py (print) are set when the block ends."""
    captured = types.SimpleNamespace(text="", py="")
    py_buf = io.StringIO()
    with tempfile.TemporaryFile() as out:
        saved = os.dup(1)
        try:
            sys.stdout.flush()
            os.dup2(out.fileno(), 1)
            with contextlib.redirect_stdout(py_buf):  # print() in the code under test lands here, whatever sys.stdout pytest set
                yield captured
        finally:
            sys.stdout.flush()
            os.dup2(saved, 1)
            os.close(saved)
            out.seek(0)
            captured.text = out.read().decode(errors="replace")
            captured.py = py_buf.getvalue()


class DropUnreadableTest(unittest.TestCase):
    def test_drops_only_unreadable_files(self):
        cov_dir = make_cov_dir(self)
        write_data_files(cov_dir)
        self.assertEqual(ptest_cov.drop_unreadable_data(cov_dir), [EMPTY_SCHEMA, MALFORMED])
        self.assertEqual(os.listdir(cov_dir), [GOOD])

    def test_readable_only_drops_nothing(self):
        cov_dir = make_cov_dir(self)
        write_good_file(cov_dir)
        self.assertEqual(ptest_cov.drop_unreadable_data(cov_dir), [])
        self.assertEqual(os.listdir(cov_dir), [GOOD])

    def test_readable_file_in_dir_with_hash_and_question_mark_survives(self):
        # a '#' or '?' in the path must not end the SQLite URI early: the readable file is read, not dropped
        cov_dir = make_cov_dir(self, prefix="test-ptest-cov-a#b?c-")
        write_good_file(cov_dir)
        self.assertEqual(ptest_cov.drop_unreadable_data(cov_dir), [])
        self.assertEqual(os.listdir(cov_dir), [GOOD])


class CovRcTest(unittest.TestCase):
    def test_rc_measures_the_given_package_dir(self):
        cov_dir = make_cov_dir(self)
        rc = ptest_cov.cov_rc(cov_dir, "/some/pkg")
        with open(rc) as f:
            self.assertIn("source = /some/pkg\n", f.read())


class ReportCovTest(unittest.TestCase):
    def test_report_combines_readable_and_names_dropped_once(self):
        cov_dir = make_cov_dir(self)
        write_data_files(cov_dir)
        with captured_stdout_fd() as captured:
            ptest_cov.report_cov(cov_dir, TOOLS)
        self.assertNotIn("CoverageWarning", captured.text)
        self.assertEqual(captured.py.count("ptest: dropped 2 unreadable coverage data file(s)"), 1)
        self.assertIn("ptest_cov.py", captured.text)
        self.assertFalse(os.path.exists(cov_dir))

    def test_combine_dir_keeps_foreign_file_and_shards(self):
        # ptest --combine DIR: the caller's folder is not removed; a foreign file in it survives
        cov_dir = make_cov_dir(self)
        write_good_file(cov_dir)
        foreign = os.path.join(cov_dir, "notes.txt")
        with open(foreign, "w") as f:
            f.write("not coverage\n")
        with captured_stdout_fd():
            ptest_cov.report_cov(cov_dir, TOOLS, owns_dir=False)
        self.assertTrue(os.path.isdir(cov_dir))
        self.assertTrue(os.path.isfile(foreign))
        self.assertTrue(os.path.isfile(os.path.join(cov_dir, GOOD)))
        self.assertEqual(sorted(os.listdir(cov_dir)), sorted([GOOD, "notes.txt"]))  # no .coverage written into DIR

    def test_failed_floor_keeps_combine_dir_shards(self):
        # a floor the data misses fails the report, and the --combine DIR shard data is still there
        cov_dir = make_cov_dir(self)
        write_good_file(cov_dir)
        root = make_cov_dir(self)
        with open(os.path.join(root, "pyproject.toml"), "w") as f:
            f.write("[tool.coverage.report]\nfail_under = 100\n")
        with captured_stdout_fd():
            rc = ptest_cov.report_cov(cov_dir, os.path.join(root, "a", "pkg"), owns_dir=False)
        self.assertNotEqual(rc, 0)
        self.assertTrue(os.path.isfile(os.path.join(cov_dir, GOOD)))
