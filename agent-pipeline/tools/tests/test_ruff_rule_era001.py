"""ruff ERA001 (commented-out code): a seeded snippet is flagged, a clean one is not."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

COMMENTED_CODE = "x = 1\n# print(x)\n# y = x + 2\n"
CLEAN = "# a plain note about x\nx = 1\n"


def ruff_codes(text):
    """Run ruff (current interpreter, isolated, ERA001 only) on text; return the rule codes it reports."""
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "snippet.py")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        proc = subprocess.run(
            [sys.executable, "-m", "ruff", "check", "--isolated", "--no-cache", "--select", "ERA001", "--output-format", "json", path],
            capture_output=True,
            text=True,
            check=False,
        )
    if proc.returncode not in (0, 1):
        raise AssertionError(f"ruff failed: {proc.stderr}")
    return [finding["code"] for finding in json.loads(proc.stdout or "[]")]


class RuffEra001Test(unittest.TestCase):
    def test_commented_out_code_is_flagged(self):
        self.assertIn("ERA001", ruff_codes(COMMENTED_CODE))

    def test_clean_snippet_is_not_flagged(self):
        self.assertEqual([], ruff_codes(CLEAN))


if __name__ == "__main__":
    unittest.main()
