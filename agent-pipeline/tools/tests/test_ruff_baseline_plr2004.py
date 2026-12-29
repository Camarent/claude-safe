"""PLR2004 baseline: any key it holds is a PLR2004 key (a missing file is an empty baseline), and ruff still reports a seeded magic value."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
BASELINE = os.path.join(ROOT, ".ruff-baseline", "PLR2004.txt")
RULE = "PLR2004"
FIELD_SEP = "\t"
FIELD_COUNT = 4
SEEDED_SOURCE = "def f(x):\n    return x == 42\n"


def key_lines(text: str) -> list[str]:
    """Return the non-blank, non-comment lines of a baseline text."""
    return [line for line in text.splitlines() if line.strip() and not line.startswith("#")]


def bad_field_lines(lines: list[str]) -> list[str]:
    """Return the keys that do not have FIELD_COUNT TAB fields or do not name RULE."""
    return [line for line in lines if len(line.split(FIELD_SEP)) != FIELD_COUNT or line.split(FIELD_SEP)[0] != RULE]


def ruff_codes(source: str) -> list[str]:
    """Return the codes ruff reports for source when only RULE is selected."""
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "snippet.py")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(source)
        proc = subprocess.run(
            [sys.executable, "-I", "-m", "ruff", "check", "--isolated", "--no-cache", "--select", RULE, "--output-format", "json", path],
            capture_output=True,
            text=True,
            check=False,
        )
    if proc.returncode not in (0, 1):
        raise AssertionError(f"ruff failed: {proc.stderr}")
    return [item["code"] for item in json.loads(proc.stdout or "[]")]


class RuffBaselinePlr2004Test(unittest.TestCase):
    def test_every_key_line_has_four_fields_for_plr2004(self):
        lines = []  # a missing file is an empty baseline: every accepted hit is fixed
        if os.path.isfile(BASELINE):
            with open(BASELINE, encoding="utf-8") as fh:
                lines = key_lines(fh.read())
        self.assertEqual(bad_field_lines(lines), [])

    def test_field_check_rejects_another_rule(self):
        # mutation check: a key naming another rule must be caught by the field test
        self.assertEqual(bad_field_lines([f"PLR0913{FIELD_SEP}a.py{FIELD_SEP}f{FIELD_SEP}1"]), [f"PLR0913{FIELD_SEP}a.py{FIELD_SEP}f{FIELD_SEP}1"])

    def test_seeded_magic_comparison_is_reported(self):
        self.assertIn(RULE, ruff_codes(SEEDED_SOURCE))


if __name__ == "__main__":
    unittest.main()
