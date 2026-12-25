"""One reader of the derived task fields: the Predicted paths and Affected tests lines of a task file are read through paths_in and task_affected_tests only. The guard scans the pipeline and localmodel sources for a regex or field call on those lines; the excluded modules are the reader module, the derive module and the writers that rewrite the line."""

import os
import re
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from localmodel.localdev_prompt import parse_header
from pipeline import plan_shape_pins
from pipeline.briefs_leads import slice_chars
from pipeline.briefs_notes import docs_written
from pipeline.configuration import LEAD_SLICE_CHARS, LEAD_SLICE_CHARS_WITH_PATTERN
from pipeline.plan_files import path_modes, paths_in

SCANNED_DIRS = ("pipeline", "localmodel")  # relative to the tools dir
EXCLUDED = frozenset(  # modules that may parse the lines: the reader (plan_files), the derive module (plan_derive) and the writers that rewrite the Predicted paths line (plan_covers, plan_fix)
    {"pipeline/plan_files.py", "pipeline/plan_derive.py", "pipeline/plan_covers.py", "pipeline/plan_fix.py"}
)
PARSE_CALL_RE = re.compile(r"(?:\bre\.\w+|\bfield|\blines|\bfield_block)\(")  # a regex or task-text field call
FIELD_NAME_RE = re.compile(r"Predicted paths|predicted paths|Affected tests")  # the two derived field names


def _parsing_lines(path) -> list[int]:
    """-> the line numbers of PATH where a regex or field call names a derived field on the same line."""
    with open(path, encoding="utf-8") as fh:
        return [n for n, line in enumerate(fh, 1) if PARSE_CALL_RE.search(line) and FIELD_NAME_RE.search(line)]


def _scanned_sources() -> list[str]:
    """-> the module paths (relative to the tools dir, POSIX separators) of every source file under SCANNED_DIRS."""
    out = []
    for sub in SCANNED_DIRS:
        for root, _, files in os.walk(os.path.join(TOOLS, sub)):
            out += [os.path.relpath(os.path.join(root, f), TOOLS).replace(os.sep, "/") for f in files if f.endswith(".py")]
    return sorted(out)


class ReaderGuardTest(unittest.TestCase):
    def test_excluded_modules_exist(self):
        missing = [m for m in sorted(EXCLUDED) if not os.path.isfile(os.path.join(TOOLS, m))]
        self.assertEqual(missing, [])

    def test_no_other_module_parses_the_derived_lines(self):
        offenders = []
        for rel in _scanned_sources():
            if rel in EXCLUDED:
                continue
            offenders += [f"{rel}:{n}" for n in _parsing_lines(os.path.join(TOOLS, rel))]
        self.assertEqual(offenders, [])


class SharedReaderTest(unittest.TestCase):
    def test_paths_in_backticks_and_rows_mark(self):
        text = "# task-1\nPredicted paths: `a/b.py` (rows), `c.md` (mass), d.py\nTest: x\n"
        self.assertEqual(paths_in(text), ["a/b.py", "c.md", "d.py"])
        self.assertEqual(path_modes(text)[0], ("a/b.py", "rows"))

    def test_slice_chars_reads_predicted_paths_through_paths_in(self):
        with_paths = "Pattern: x.py:1\nPredicted paths: `x.py`\n"
        without = "Pattern: x.py:1\n"
        self.assertEqual(slice_chars(with_paths), LEAD_SLICE_CHARS_WITH_PATTERN)
        self.assertEqual(slice_chars(without), LEAD_SLICE_CHARS)

    def test_docs_written_reads_predicted_paths_through_paths_in(self):
        text = "Predicted paths: `docs/a.md` (rows), `b.py`\nOutputs: none\n"
        self.assertEqual(docs_written(text), {"docs/a.md"})

    def test_parse_header_paths_through_paths_in(self):
        text = "# task-1\n- Predicted paths: `a.py` (rows), `b/c.py`\nTest (loop): `python3 -m unittest x -q`\nturns: 5\n"
        hdr = parse_header(text)
        self.assertEqual(hdr["paths"], "a.py, b/c.py")
        self.assertEqual(hdr["test"], "python3 -m unittest x -q")
        self.assertEqual(hdr["turns"], 5)

    def test_listed_tests_through_task_affected_tests(self):
        text = "Affected tests: `tests/test_a.py`, test_b.py\n"
        self.assertEqual(plan_shape_pins._listed_tests(text), {"tests/test_a.py", "test_a.py", "test_b.py"})
        self.assertEqual(plan_shape_pins._listed_tests("Affected tests: none\n"), set())


if __name__ == "__main__":
    unittest.main()
