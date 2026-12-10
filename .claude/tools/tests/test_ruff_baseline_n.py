"""Baseline of the pep8-naming (N) rules: the committed files are well formed, and ruff reports N802 on a CamelCase name.

Each N rule has its own file in .ruff-baseline (written by ruff_baseline.py --write); a line is rule TAB path TAB symbol."""

import glob
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
BASELINE_DIR = os.path.join(REPO, ".ruff-baseline")
FIELDS = 4
CAMEL_NAME_SNIPPET = "def BadName():\n    return 1\n"


def _malformed_lines(text, rule):
    """-> the key lines of TEXT (baseline of RULE) that are not rule TAB path TAB symbol TAB n with the rule code and a digit count."""
    bad = []
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) != FIELDS or parts[0] != rule or not all(parts[1:3]) or not parts[3].isdigit():
            bad.append(line)
    return bad


def _n_baseline_files():
    """-> the paths of the N rule baseline files, one per rule code."""
    return sorted(glob.glob(os.path.join(BASELINE_DIR, "N*.txt")))


def _ruff_n(snippet):
    """-> (exit code, output) of ruff with the N rules only, isolated from project config, on one snippet file."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "snippet.py")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(snippet)
        proc = subprocess.run(
            [sys.executable, "-I", "-m", "ruff", "check", "--isolated", "--no-cache", "--select", "N", path],
            capture_output=True,
            text=True,
            check=False,
        )
        return proc.returncode, proc.stdout + proc.stderr


class RuffBaselineNTest(unittest.TestCase):
    def test_baseline_files_exist(self):
        self.assertTrue(_n_baseline_files(), "no N rule baseline file in .ruff-baseline")

    def test_baseline_lines_are_well_formed(self):
        for path in _n_baseline_files():
            rule = os.path.splitext(os.path.basename(path))[0]
            with self.subTest(file=rule), open(path, encoding="utf-8") as fh:
                self.assertEqual(_malformed_lines(fh.read(), rule), [])

    def test_malformed_line_is_reported(self):
        text = "N802\tpath.py\n"  # two fields: the symbol is missing
        self.assertEqual(_malformed_lines(text, "N802"), ["N802\tpath.py"])

    def test_wrong_rule_code_is_reported(self):
        text = "N801\tpath.py\tSymbol\n"  # filed under N802, so its code does not match
        self.assertEqual(_malformed_lines(text, "N802"), ["N801\tpath.py\tSymbol"])

    def test_camel_case_function_is_reported_as_n802(self):
        rc, out = _ruff_n(CAMEL_NAME_SNIPPET)
        self.assertNotEqual(rc, 0, out)
        self.assertIn("N802", out)


if __name__ == "__main__":
    unittest.main()
