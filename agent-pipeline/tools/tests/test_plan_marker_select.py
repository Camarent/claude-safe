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
from pipeline.pytest_words import marker_runs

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
        test_file = os.path.join(self.ws, TEST_FILE)
        os.makedirs(os.path.dirname(test_file), exist_ok=True)
        with open(test_file, "w", encoding="utf-8") as f:
            f.write("def test_plain():\n    pass\n")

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

    def test_qrun_wrapped_pytest_reads_the_marker_expression_after_the_double_dash(self):
        self.task(f"Test: `cs-qrun -- pytest -m slow {TEST_FILE}`")
        fake = FakeCollect(count=0)
        probs = check_empty_marker(self.d, TID, self.ws, collect=fake)
        self.assertEqual(len(probs), 1)
        self.assertEqual(fake.calls[0][-3:], ["-m", "slow", TEST_FILE])

    def test_a_flag_without_a_value_before_pytest_does_not_hide_the_marker(self):
        for wrapper in ("setsid -w", "setsid --wait", "env -v", "uv run --frozen", "uv run -q", "xvfb-run -a"):
            with self.subTest(wrapper):
                self.assertEqual(marker_runs(f"{wrapper} pytest -m slow {TEST_FILE}"), [("slow", [TEST_FILE])])

    def test_a_pytest_word_that_is_an_option_value_is_not_the_command(self):
        for option in ("--with", "--from", "--with-editable", "--spec"):
            with self.subTest(option):
                self.assertEqual(marker_runs(f"uv run {option} pytest mytool -m slow {TEST_FILE}"), [])
        self.assertEqual(marker_runs(f"uv run -w pytest python -m pytest {TEST_FILE} -m slow"), [("slow", [TEST_FILE])])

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

    def test_a_file_the_task_has_yet_to_create_is_not_collected(self):
        for files in ("tests/test_new.py", f"{TEST_FILE} tests/test_new.py::test_x"):
            with self.subTest(files=files):
                self.task(f"Test: `cs-qrun -- pytest -m slow {files}`")
                fake = FakeCollect(error=RuntimeError("pytest exit 4: file or directory not found"))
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

    def check(self) -> list[str]:
        return check_browser_marker(self.d, TID, self.ws)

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

    def test_file_without_browser_mark_passes(self):
        self.task(f"Test: python3 -m pytest {PLAIN_FILE}")
        self.assertEqual(self.check(), [])

    def test_missing_file_passes(self):
        self.task("Test: python3 -m pytest tests/test_not_yet.py")
        self.assertEqual(self.check(), [])

    def test_non_pytest_line_passes(self):
        self.task(f"Test: `cs-qrun -- scripts/dev.sh ptest {BROWSER_FILE}`")
        self.assertEqual(self.check(), [])
