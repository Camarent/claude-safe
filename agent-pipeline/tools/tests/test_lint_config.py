"""Lint config: blanket suppressions and blind excepts are flagged by the repo pyproject ruff config."""

import os
import subprocess
import sys
import tomllib
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from repo_layout import pipeline_src

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
TOOLS = os.path.join(str(pipeline_src(__file__)), "tools")
# Probe path under agent-pipeline/tools: ruff takes the pyproject from here; the file itself is never written.
PROBE = os.path.join(TOOLS, "_lint_probe.py")
BLANKET_NOQA = "PGH004"
BLANKET_TYPE_IGNORE = "PGH003"
BLIND_EXCEPT = "BLE001"


def _ruff(source):
    """Run ruff check with the repo config on source; return (exit code, concise output)."""
    proc = subprocess.run(
        ["ruff", "check", "--stdin-filename", PROBE, "--output-format", "concise", "-"],
        input=source,
        capture_output=True,
        text=True,
        cwd=REPO,
        check=False,
    )
    return proc.returncode, proc.stdout


class LintConfigTest(unittest.TestCase):
    def test_bare_noqa_is_flagged(self):
        rc, out = _ruff("import os  # noqa\n")
        self.assertNotEqual(rc, 0)
        self.assertIn(BLANKET_NOQA, out)

    def test_noqa_with_code_passes(self):
        rc, out = _ruff("import os  # noqa: F401\n")
        self.assertEqual(rc, 0, out)

    def test_bare_type_ignore_is_flagged(self):
        rc, out = _ruff('x: int = "a"  # type: ignore\n')
        self.assertNotEqual(rc, 0)
        self.assertIn(BLANKET_TYPE_IGNORE, out)

    def test_type_ignore_with_code_passes(self):
        rc, out = _ruff('x: int = "a"  # type: ignore[assignment]\n')
        self.assertEqual(rc, 0, out)

    def test_blind_except_is_flagged(self):
        rc, out = _ruff("try:\n    pass\nexcept Exception:\n    value = None\n")
        self.assertNotEqual(rc, 0)
        self.assertIn(BLIND_EXCEPT, out)

    def test_blind_except_with_code_and_reason_passes(self):
        rc, out = _ruff("try:\n    pass\nexcept Exception:  # noqa: BLE001  # KEEP: fixture reason\n    value = None\n")
        self.assertEqual(rc, 0, out)


class MypyUntypedDefsTest(unittest.TestCase):
    def _mypy_table(self):
        with open(os.path.join(REPO, "pyproject.toml"), "rb") as fh:
            return tomllib.load(fh)["tool"]["mypy"]

    def test_mypy_checks_untyped_defs_by_default(self):
        self.assertIs(self._mypy_table().get("check_untyped_defs"), True)

    def test_no_mypy_override_turns_untyped_defs_checking_off(self):
        for override in self._mypy_table().get("overrides", []):
            self.assertIsNot(override.get("check_untyped_defs"), False, override.get("module"))


if __name__ == "__main__":
    unittest.main()
