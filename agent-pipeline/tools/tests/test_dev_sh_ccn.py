"""scripts/dev.sh ccn: an optional -C N and PATHs replace the default limit 15 and agent-pipeline/tools."""

import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.support.tmpdirs import tracked_mkdtemp

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DEV_SH = os.path.join(ROOT, "scripts", "dev.sh")

# CCN 13: one function with 12 if-statements (1 + 12 decision points)
CCN13 = "def busy(x):\n" + "".join(f"    if x == {i}:\n        return {i}\n" for i in range(12)) + "    return -1\n"
# CCN 13 in JavaScript: one function with 12 if-statements (1 + 12 decision points)
CCN13_JS = "function busy(x) {\n" + "".join(f"  if (x === {i}) {{ return {i}; }}\n" for i in range(12)) + "  return -1;\n}\n"


class CcnArgsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tracked_mkdtemp()
        with open(os.path.join(self.tmp, "busy.py"), "w", encoding="utf-8") as f:
            f.write(CCN13)

    def _ccn(self, *args):
        return subprocess.run([DEV_SH, "ccn", *args], cwd=ROOT, capture_output=True, text=True, timeout=300, check=False)

    def test_limit_15_passes_ccn13(self):
        r = self._ccn("-C", "15", self.tmp)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_limit_12_fails_ccn13(self):
        r = self._ccn("-C", "12", self.tmp)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("busy", r.stdout)

    def test_js_over_limit_fails(self):
        # the .js file is over CCN 12 only when lizard reads JavaScript (-l javascript in ccn_check)
        js_dir = tracked_mkdtemp()
        with open(os.path.join(js_dir, "busy.js"), "w", encoding="utf-8") as f:
            f.write(CCN13_JS)
        r = self._ccn("-C", "12", js_dir)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("busy", r.stdout)

    def test_go_over_limit_fails(self):
        go_dir = tracked_mkdtemp()
        branches = "".join(f"\tif n == {i} {{\n\t\treturn {i}\n\t}}\n" for i in range(12))
        with open(os.path.join(go_dir, "busy.go"), "w", encoding="utf-8") as f:
            f.write(f"package x\n\nfunc busy(n int) int {{\n{branches}\treturn -1\n}}\n")
        self.assertEqual(self._ccn("-C", "13", go_dir).returncode, 0)
        r = self._ccn("-C", "12", go_dir)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("busy", r.stdout)


if __name__ == "__main__":
    unittest.main()
