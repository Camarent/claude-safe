"""plan_marker_select: a `Test:` line with pytest `-m EXPR` that collects zero tests is a marker-empty: error; a collected test or no -m is not."""

import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import MARKER_EMPTY_PREFIX
from pipeline.configuration.planning_testcmd import BROWSER_MARKER, BROWSER_MARKER_PREFIX
from pipeline.plan_marker_select import PytestUnavailableError, check_browser_marker, check_empty_marker, collect_count

TID = "task-1"  # task id under test; a named constant keeps the asserts free of path-like literals
TEST_FILE = "tests/test_thing.py"  # the file a Test: line names in these cases
EMPTY_LINE = f"Test: python3 -m pytest {TEST_FILE} -m slow"
ONE_LINE = f"Test: python3 -m pytest {TEST_FILE} -m fast"
NO_MARKER_LINE = f"Test: python3 -m pytest {TEST_FILE}"


class FakeCollect:
    """Stands in for the pytest --collect-only run: returns `count` and records each argv it was given."""

    def __init__(self, count: int = 0, error: Exception | None = None):
        self.count = count
        self.error = error
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str], cwd: str) -> int:
        self.calls.append(argv)
        if self.error is not None:
            raise self.error
        return self.count


class MarkerSelectTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.ws = td.name
        self.d = os.path.join(self.ws, ".work", "s")
        os.makedirs(self.d)

    def task(self, test_line: str) -> None:
        with open(os.path.join(self.d, TID + ".md"), "w", encoding="utf-8") as f:
            f.write(f"# {TID}\n\n{test_line}\n")

    def test_zero_collected_is_error(self):
        self.task(EMPTY_LINE)
        fake = FakeCollect(count=0)
        probs = check_empty_marker(self.d, TID, self.ws, collect=fake)
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(MARKER_EMPTY_PREFIX))
        self.assertIn("-m slow", probs[0])
        self.assertEqual(fake.calls[0][-3:], ["-m", "slow", TEST_FILE])

    def test_one_collected_passes(self):
        self.task(ONE_LINE)
        self.assertEqual(check_empty_marker(self.d, TID, self.ws, collect=FakeCollect(count=1)), [])

    def test_uv_wrapper_form_uses_the_marker_expression_not_the_with_value(self):
        self.task(f"Test: `cs-qrun -- uv run --with pytest python -m pytest {TEST_FILE} -m slow`")
        fake = FakeCollect(count=1)
        self.assertEqual(check_empty_marker(self.d, TID, self.ws, collect=fake), [])
        self.assertEqual(fake.calls[0][-3:], ["-m", "slow", TEST_FILE])

    def test_attached_marker_option_is_read(self):
        self.task(f"Test: `cs-qrun -- python3 -m pytest {TEST_FILE} -mslow`")
        fake = FakeCollect(count=0)
        probs = check_empty_marker(self.d, TID, self.ws, collect=fake)
        self.assertEqual(len(probs), 1)
        self.assertEqual(fake.calls[0][-3:], ["-m", "slow", TEST_FILE])

    def test_no_marker_never_collects(self):
        self.task(NO_MARKER_LINE)
        fake = FakeCollect(count=0)
        self.assertEqual(check_empty_marker(self.d, TID, self.ws, collect=fake), [])
        self.assertEqual(fake.calls, [])

    def test_collect_failure_is_reported_not_passed(self):
        self.task(EMPTY_LINE)
        probs = check_empty_marker(self.d, TID, self.ws, collect=FakeCollect(error=RuntimeError("pytest exit 4")))
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(MARKER_EMPTY_PREFIX))
        self.assertIn("cannot collect", probs[0])

    def test_missing_pytest_is_reported(self):
        self.task(EMPTY_LINE)
        probs = check_empty_marker(self.d, TID, self.ws, collect=FakeCollect(error=OSError("no python3")))
        self.assertEqual(len(probs), 1)
        self.assertIn("cannot collect", probs[0])

    def test_timeout_is_reported(self):
        self.task(EMPTY_LINE)
        err = subprocess.TimeoutExpired(cmd="pytest", timeout=1)
        probs = check_empty_marker(self.d, TID, self.ws, collect=FakeCollect(error=err))
        self.assertEqual(len(probs), 1)
        self.assertIn("cannot collect", probs[0])

    def test_pytest_unavailable_is_skipped(self):
        self.task(EMPTY_LINE)
        fake = FakeCollect(error=PytestUnavailableError("No module named pytest"))
        self.assertEqual(check_empty_marker(self.d, TID, self.ws, collect=fake), [])
        self.assertEqual(len(fake.calls), 1)

    def test_collect_count_no_pytest_module_raises_unavailable(self):
        argv = ["python3", "-c", "import sys; sys.stderr.write('No module named pytest'); sys.exit(1)"]
        with self.assertRaises(PytestUnavailableError):
            collect_count(argv, self.ws)

    def test_collect_count_other_missing_module_is_plain_runtime_error(self):
        argv = ["python3", "-c", "import sys; sys.stderr.write('No module named pytest_other'); sys.exit(1)"]
        with self.assertRaises(RuntimeError) as ctx:
            collect_count(argv, self.ws)
        self.assertNotIsInstance(ctx.exception, PytestUnavailableError)


BROWSER_FILE = "tests/test_ui.py"  # a test file that marks its test as a browser test in these cases
PLAIN_FILE = "tests/test_plain.py"  # a test file with no browser mark
BUILD = "npm run build"  # the project's webtest_build command in these cases
BROWSER_MARK_SRC = f"import pytest\n\n@pytest.mark.{BROWSER_MARKER}\ndef test_page():\n    pass\n"
PLAIN_SRC = "def test_plain():\n    pass\n"


class BrowserMarkerTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.ws = td.name
        self.d = os.path.join(self.ws, ".work", "s")
        os.makedirs(self.d)
        os.makedirs(os.path.join(self.ws, "tests"))
        self.write(BROWSER_FILE, BROWSER_MARK_SRC)
        self.write(PLAIN_FILE, PLAIN_SRC)

    def write(self, rel: str, text: str) -> None:
        with open(os.path.join(self.ws, rel), "w", encoding="utf-8") as f:
            f.write(text)

    def task(self, test_line: str) -> None:
        with open(os.path.join(self.d, TID + ".md"), "w", encoding="utf-8") as f:
            f.write(f"# {TID}\n\n{test_line}\n")

    def check(self, build: str | None = None) -> list[str]:
        return check_browser_marker(self.d, TID, self.ws, build)

    def test_browser_file_without_m_is_error(self):
        self.task(f"Test: python3 -m pytest {BROWSER_FILE}")
        probs = self.check()
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(BROWSER_MARKER_PREFIX))
        self.assertIn("no `-m` expression", probs[0])

    def test_browser_file_with_other_m_is_error(self):
        self.task(f"Test: python3 -m pytest {BROWSER_FILE} -m slow")
        probs = self.check()
        self.assertEqual(len(probs), 1)
        self.assertIn("`-m slow`", probs[0])

    def test_browser_file_with_m_browser_passes(self):
        self.task(f"Test: python3 -m pytest {BROWSER_FILE} -m {BROWSER_MARKER}")
        self.assertEqual(self.check(), [])

    def test_browser_file_with_m_browser_and_build_passes(self):
        self.task(f"Test: `cs-qrun -- {BUILD} && python3 -m pytest {BROWSER_FILE} -m {BROWSER_MARKER}`")
        self.assertEqual(self.check(BUILD), [])

    def test_browser_file_without_build_in_line_is_error(self):
        self.task(f"Test: python3 -m pytest {BROWSER_FILE} -m {BROWSER_MARKER}")
        probs = self.check(BUILD)
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(BROWSER_MARKER_PREFIX))
        self.assertIn(BUILD, probs[0])

    def test_no_build_setting_demands_no_build(self):
        self.task(f"Test: python3 -m pytest {BROWSER_FILE} -m {BROWSER_MARKER}")
        self.assertEqual(self.check(None), [])

    def test_file_without_browser_mark_passes(self):
        self.task(f"Test: python3 -m pytest {PLAIN_FILE}")
        self.assertEqual(self.check(BUILD), [])

    def test_missing_file_passes(self):
        self.task("Test: python3 -m pytest tests/test_not_yet.py")
        self.assertEqual(self.check(BUILD), [])

    def test_non_pytest_line_passes(self):
        self.task(f"Test: `cs-qrun -- scripts/dev.sh ptest {BROWSER_FILE}`")
        self.assertEqual(self.check(BUILD), [])
