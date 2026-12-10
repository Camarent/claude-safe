"""ruff PERF rules: a for loop that only appends is reported, a comprehension is not."""

import os
import subprocess
import sys
import tempfile
import unittest

DIRTY = """\
def double(items):
    out = []
    for x in items:
        out.append(x * 2)
    return out
"""

CLEAN = """\
def double(items):
    return [x * 2 for x in items]
"""


class RuffRulePerfTest(unittest.TestCase):
    def ruff_perf(self, source):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "snippet.py")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(source)
            proc = subprocess.run(
                [sys.executable, "-m", "ruff", "check", "--isolated", "--no-cache", "--select", "PERF", path],
                capture_output=True,
                text=True,
                check=False,
            )
        return proc.returncode, proc.stdout

    def test_append_loop_is_reported(self):
        rc, out = self.ruff_perf(DIRTY)
        self.assertNotEqual(rc, 0, out)
        self.assertIn("PERF401", out)

    def test_comprehension_is_not_reported(self):
        rc, out = self.ruff_perf(CLEAN)
        self.assertEqual(rc, 0, out)


if __name__ == "__main__":
    unittest.main()
