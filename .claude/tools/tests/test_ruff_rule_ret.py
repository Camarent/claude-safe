"""ruff RET: an else after a return is reported; a clean snippet is not.

Runs the current interpreter's ruff, isolated from project config, on one snippet in a temp dir."""

import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ELSE_AFTER_RETURN = "def sign(x):\n    if x < 0:\n        return -1\n    else:\n        return 1\n"
CLEAN = "def sign(x):\n    if x < 0:\n        return -1\n    return 1\n"
RET_RULE = "RET505"


class RuffRuleRetTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = os.path.realpath(t.name)

    def ruff_output(self, source):
        path = os.path.join(self.d, "snippet.py")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(source)
        proc = subprocess.run(
            [sys.executable, "-m", "ruff", "check", "--isolated", "--no-cache", "--select", "RET", "--output-format", "concise", path],
            capture_output=True,
            text=True,
            check=False,
        )
        return proc.returncode, proc.stdout

    def test_else_after_return_is_reported(self):
        rc, out = self.ruff_output(ELSE_AFTER_RETURN)
        self.assertEqual(rc, 1, out)
        self.assertIn(RET_RULE, out)

    def test_clean_snippet_is_not_reported(self):
        rc, out = self.ruff_output(CLEAN)
        self.assertEqual(rc, 0, out)
        self.assertNotIn(RET_RULE, out)


if __name__ == "__main__":
    unittest.main()
