"""`scripts/dev.sh check` runs every step and names every red one; `fix FILE...` touches the given Python files only."""

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.support.tmpdirs import tracked_mkdtemp

REPO_ROOT = Path(__file__).resolve().parents[3]
# stands in for uv: logs the call, and is red for ruff check and mypy
FAKE_UV = """#!/bin/sh
shift 3
echo "$*" >> "$CALLS"
case "$*" in
  "ruff check .") echo LINT-FINDING; exit 1 ;;
  mypy) echo TYPE-FINDING; seq 1 200; echo TYPE-END; exit 1 ;;
esac
"""


class DevShStepsTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tracked_mkdtemp())
        (self.root / "scripts").mkdir()
        shutil.copy2(REPO_ROOT / "scripts" / "dev.sh", self.root / "scripts" / "dev.sh")
        for path, text in (("uv", FAKE_UV), ("scripts/lint-tools.sh", "#!/bin/sh\n")):
            (self.root / path).write_text(text, encoding="utf-8")
            (self.root / path).chmod(0o755)
        self.calls = self.root / "calls"

    def dev_sh(self, *args):
        env = {**os.environ, "UV_BIN": str(self.root / "uv"), "CALLS": str(self.calls), "TMPDIR": str(self.root)}
        return subprocess.run([str(self.root / "scripts" / "dev.sh"), *args], env=env, capture_output=True, text=True, check=False)

    def test_check_runs_the_steps_after_a_red_one_and_its_end_names_each_red_one(self):
        done = self.dev_sh("check")
        self.assertEqual(done.returncode, 1)
        tail = "\n".join(done.stdout.splitlines()[-40:])  # what a red job check hands to the dev
        for text in ("LINT-FINDING", "TYPE-END", "2 of 9 steps red: lint types"):
            self.assertIn(text, tail)
        self.assertIn("ptest.py", self.calls.read_text(encoding="utf-8"))  # treeguards, the last step, ran
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.startswith("tmp")], [])

    def test_green_steps_exit_zero(self):
        done = self.dev_sh("quick")
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)

    def test_fix_with_files_runs_on_the_python_ones(self):
        self.assertEqual(self.dev_sh("fix", "a.py", "notes.md").returncode, 0)
        calls = self.calls.read_text(encoding="utf-8").splitlines()
        self.assertEqual(calls, ["ruff check --fix --unfixable F401 a.py", "ruff format a.py"])
        self.assertEqual(self.dev_sh("fix", "notes.md").returncode, 0)
        self.assertEqual(self.calls.read_text(encoding="utf-8").splitlines(), calls)


if __name__ == "__main__":
    unittest.main()
