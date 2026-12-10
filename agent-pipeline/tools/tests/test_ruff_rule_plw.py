"""PLW rules: ruff reports each hit snippet under --select PLW, and not the clean form.

PLW1508 (env default must be str): a non-str default of os.environ.get is reported, the str form is not.
PLW0603 (global statement): a `global` used to update a module variable is reported, the cell write is not."""

import os
import subprocess
import sys
import tempfile
import unittest

HIT = 'import os\nTURNS = int(os.environ.get("HAIKU_CONTEXT_TURNS", 6))\n'
CLEAN = 'import os\nTURNS = int(os.environ.get("HAIKU_CONTEXT_TURNS", "6"))\n'
HIT_GLOBAL = "_active = 0\n\ndef run():\n    global _active\n    _active += 1\n"
CLEAN_GLOBAL = "_active = [0]  # a cell: the update needs no `global`\n\ndef run():\n    _active[0] += 1\n"


def _ruff_plw(snippet):
    """-> (exit code, output) of ruff with PLW only, isolated from any project config, on one snippet file."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "snippet.py")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(snippet)
        proc = subprocess.run(
            [sys.executable, "-I", "-m", "ruff", "check", "--isolated", "--no-cache", "--select", "PLW", path],
            capture_output=True,
            text=True,
            check=False,
        )
        return proc.returncode, proc.stdout + proc.stderr


class RuffRulePlwTest(unittest.TestCase):
    def test_non_str_env_default_is_reported(self):
        rc, out = _ruff_plw(HIT)
        self.assertNotEqual(rc, 0, out)
        self.assertIn("PLW1508", out)

    def test_str_env_default_is_not_reported(self):
        rc, out = _ruff_plw(CLEAN)
        self.assertEqual(rc, 0, out)
        self.assertNotIn("PLW1508", out)

    def test_global_statement_is_reported(self):
        rc, out = _ruff_plw(HIT_GLOBAL)
        self.assertNotEqual(rc, 0, out)
        self.assertIn("PLW0603", out)

    def test_cell_write_is_not_reported(self):
        rc, out = _ruff_plw(CLEAN_GLOBAL)
        self.assertEqual(rc, 0, out)
        self.assertNotIn("PLW0603", out)


if __name__ == "__main__":
    unittest.main()
