"""ruff C901 at max-complexity 15: a generated 16-branch function is reported, a 3-branch one is not."""

import os
import subprocess
import tempfile
import unittest

MAX_COMPLEXITY = 15


def branchy_module(branches):
    """-> source of one function with BRANCHES if-statements (complexity BRANCHES + 1)."""
    lines = ["def f(x):"]
    lines += [f"    if x == {i}:\n        return {i}" for i in range(branches)]
    lines.append("    return -1")
    return "\n".join(lines) + "\n"


class RuffC901Test(unittest.TestCase):
    def ruff_c901(self, branches):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        path = os.path.join(t.name, "mod.py")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(branchy_module(branches))
        proc = subprocess.run(
            [
                "ruff",
                "check",
                "--no-cache",
                "--isolated",
                "--select",
                "C901",
                "--config",
                f"lint.mccabe.max-complexity={MAX_COMPLEXITY}",
                "--output-format",
                "concise",
                path,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        return proc.returncode, proc.stdout

    def test_sixteen_branches_is_reported(self):
        rc, out = self.ruff_c901(16)
        self.assertEqual(rc, 1, out)
        self.assertIn("C901", out)

    def test_three_branches_is_not_reported(self):
        rc, out = self.ruff_c901(3)
        self.assertEqual(rc, 0, out)
        self.assertNotIn("C901", out)


if __name__ == "__main__":
    unittest.main()
