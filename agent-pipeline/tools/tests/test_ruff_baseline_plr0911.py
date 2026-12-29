"""PLR0911 baseline: its lines are well formed (a missing file is an empty baseline), and ruff reports too many returns at its default limit."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
BASELINE = os.path.join(REPO, ".ruff-baseline", "PLR0911.txt")
RULE = "PLR0911"
TAB = "\t"


def _ruff_codes(source):
    """-> the rule codes ruff reports for SOURCE, checked with PLR0911 only, default settings, in a fresh folder."""
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "sample.py")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(source)
        proc = subprocess.run(
            [sys.executable, "-m", "ruff", "check", "--isolated", "--no-cache", "--select", RULE, "--output-format", "json", path],
            cwd=folder,
            capture_output=True,
            text=True,
            check=False,
        )
    return [item["code"] for item in json.loads(proc.stdout or "[]")]


def _function_with_returns(count):
    """-> the source of one function with COUNT return statements, each on its own branch."""
    lines = ["def pick(value):"]
    for i in range(count - 1):
        lines += [f"    if value == {i}:", f"        return {i}"]
    lines.append(f"    return {count - 1}")
    return "\n".join(lines) + "\n"


class BaselineFileTest(unittest.TestCase):
    def test_every_line_is_rule_path_symbol(self):
        keys = []  # a missing file is an empty baseline: every accepted hit is fixed
        if os.path.isfile(BASELINE):
            with open(BASELINE, encoding="utf-8") as fh:
                keys = [line.rstrip("\n") for line in fh if line.strip() and not line.startswith("#")]
        for key in keys:
            fields = key.split(TAB)
            self.assertEqual(len(fields), 4, f"not rule TAB path TAB symbol TAB count: {key!r}")
            rule, path, symbol, count = fields
            self.assertTrue(count.isdigit(), f"count is not a number: {key!r}")
            self.assertEqual(rule, RULE)
            self.assertTrue(path.endswith(".py"), f"not a Python path: {path!r}")
            self.assertTrue(os.path.isfile(os.path.join(REPO, path)), f"baseline path gone: {path!r}")
            self.assertTrue(symbol.isidentifier(), f"symbol is not a name: {symbol!r}")


class RuffReportsReturnsTest(unittest.TestCase):
    def test_seven_returns_are_reported(self):
        self.assertIn(RULE, _ruff_codes(_function_with_returns(7)))

    def test_six_returns_are_not_reported(self):
        self.assertNotIn(RULE, _ruff_codes(_function_with_returns(6)))


if __name__ == "__main__":
    unittest.main()
