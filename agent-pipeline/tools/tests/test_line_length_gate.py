"""line length gate: a new line over the pyproject line-length fails the E501 baseline check, one at the limit passes; the real rules list holds E501.

Each test seeds a temp tree with a pyproject line-length and one module; the E501 baseline lives in that tree too."""

import contextlib
import io
import os
import sys
import tempfile
import tomllib
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ruff_baseline
from pipeline.configuration import (
    RUFF_BASELINE_DIR,
    RUFF_BASELINE_EXT,
    RUFF_BASELINE_RULES_KEY,
    RUFF_BASELINE_TABLE,
    RUFF_PYPROJECT,
    RUFF_TOOL_TABLE,
)

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.join(TOOLS, os.pardir, os.pardir)
LIMIT = 160  # the line-length of the temp tree's pyproject; the real repo sets the same value
RULE = "E501"
SCAN = "tools"


def _line(length):
    """-> one code line of exactly LENGTH characters (a comment of one word would be exempt from E501)."""
    return "x = '" + "a" * (length - 6) + "'"


class LineLengthGateTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = os.path.realpath(t.name)
        os.makedirs(os.path.join(self.d, SCAN))
        self.src = os.path.join(self.d, SCAN, "mod.py")
        with open(os.path.join(self.d, RUFF_PYPROJECT), "w", encoding="utf-8") as fh:
            fh.write(f"[tool.ruff]\nline-length = {LIMIT}\n")

    def put(self, text):
        with open(self.src, "w", encoding="utf-8") as fh:
            fh.write(text)

    def run_main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = ruff_baseline.main(["--dir", self.d, "--scan", SCAN, *args])
        return code, out.getvalue()

    def test_new_long_line_fails(self):
        self.assertEqual(len(_line(LIMIT + 1)), LIMIT + 1)
        self.put(_line(LIMIT + 1) + "\n")
        code, out = self.run_main("--check", "--rules", RULE)
        self.assertEqual(code, 1)
        self.assertIn("not in baseline", out)

    def test_line_at_limit_passes(self):
        self.assertEqual(len(_line(LIMIT)), LIMIT)
        self.put(_line(LIMIT) + "\n")
        code, _out = self.run_main("--check", "--rules", RULE)
        self.assertEqual(code, 0)

    def test_real_rules_list_holds_e501(self):
        with open(os.path.join(REPO, RUFF_PYPROJECT), "rb") as fh:
            rules = tomllib.load(fh)[RUFF_TOOL_TABLE][RUFF_BASELINE_TABLE][RUFF_BASELINE_RULES_KEY]
        self.assertIn(RULE, rules)
        self.assertTrue(os.path.isfile(os.path.join(REPO, RUFF_BASELINE_DIR, RULE + RUFF_BASELINE_EXT)))


if __name__ == "__main__":
    unittest.main()
