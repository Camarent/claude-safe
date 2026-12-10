"""ruff rule A (builtin shadowing): a parameter named `id` is reported, a clean snippet is not."""

import os
import subprocess
import sys
import tempfile
import unittest

SHADOWING_SNIPPET = "def show(id):\n    return id\n"
CLEAN_SNIPPET = "def show(item_id):\n    return item_id\n"
RUFF_ARGS = ["-I", "-m", "ruff", "check", "--isolated", "--no-cache", "--select", "A", "--output-format", "concise"]


class RuffRuleATest(unittest.TestCase):
    def ruff_on(self, source):
        """Run ruff with rule A on one file holding SOURCE; -> (exit code, ruff output)."""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "snippet.py")
            with open(path, "w", encoding="utf-8") as f:
                f.write(source)
            r = subprocess.run([sys.executable, *RUFF_ARGS, path], capture_output=True, text=True, check=False, cwd=d)
        return r.returncode, r.stdout + r.stderr

    def test_parameter_named_id_is_reported(self):
        code, out = self.ruff_on(SHADOWING_SNIPPET)
        self.assertEqual(code, 1, out)
        self.assertIn("A002", out)

    def test_clean_snippet_is_not_reported(self):
        code, out = self.ruff_on(CLEAN_SNIPPET)
        self.assertEqual(code, 0, out)
        self.assertNotIn("A002", out)
