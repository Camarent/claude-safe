"""`scripts/dev.sh check` runs every step of its list, is red when any one is, and names every red one; `fix FILE...` touches the given Python files only."""

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.support.ci_drift import check_steps
from tests.support.tmpdirs import tracked_mkdtemp

REPO_ROOT = Path(__file__).resolve().parents[3]
# stands in for uv, node and the shell linters: logs the call, and is red when the call holds a line of RED
FAKE_TOOL = """#!/bin/sh
echo "$(basename "$0") $*" >> "$CALLS"
if [ -n "$RED" ] && echo "$*" | grep -qF -e "$RED"; then echo FINDING; seq 1 200; echo "END of $*"; exit 1; fi
"""
# a part of the call that each step of check makes
STEP_CALLS = {
    "uxshots": "test_ux_shots.js",
    "lockcheck": "--dry-run",
    "lint": "ruff check .",
    "fmtcheck": "ruff format --check",
    "types": "mypy",
    "public": "public_words_baseline.py",
    "links": "docs_links.py",
    "stale": "stale_names.py",
    "agentcap": "test_agent_rules.py",
    "nameguards": "test_configuration_values.py",
    "treeguards": "test_private_imports.py",
    "dead": "vulture",
    "sec": "bandit",
    "ccn": "lizard",
    "ruffbase": "ruff_baseline.py",
    "nolit": "no_pipeline_literals.py",
    "itest": "tests/integration",
}


class DevShStepsTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tracked_mkdtemp())
        (self.root / "scripts").mkdir()
        shutil.copy2(REPO_ROOT / "scripts" / "dev.sh", self.root / "scripts" / "dev.sh")
        for path, text in (("uv", FAKE_TOOL), ("node", FAKE_TOOL), ("scripts/lint-tools.sh", "#!/bin/sh\nexit ${SHLINT_CODE:-0}\n")):
            (self.root / path).write_text(text, encoding="utf-8")
            (self.root / path).chmod(0o755)
        self.calls = self.root / "calls"

    def dev_sh(self, *args, red="", **extra):
        path = f"{self.root}{os.pathsep}{os.environ['PATH']}"
        env = {**os.environ, "UV_BIN": str(self.root / "uv"), "PATH": path, "CALLS": str(self.calls), "TMPDIR": str(self.root), "RED": red, **extra}
        return subprocess.run([str(self.root / "scripts" / "dev.sh"), *args], env=env, capture_output=True, text=True, check=False)

    def test_a_miss_in_any_step_turns_check_red(self):
        steps = check_steps((REPO_ROOT / "scripts" / "dev.sh").read_text(encoding="utf-8"))
        self.assertEqual(set(steps), {*STEP_CALLS, "shlint"})
        for step in steps:
            with self.subTest(step):
                done = self.dev_sh("check", SHLINT_CODE="1") if step == "shlint" else self.dev_sh("check", red=STEP_CALLS[step])
                self.assertEqual(done.returncode, 1)
                self.assertIn(f"1 of {len(steps)} steps red: {step}", done.stdout.splitlines()[-1])

    def test_check_runs_the_steps_after_a_red_one_and_its_end_names_each_red_one(self):
        done = self.dev_sh("check", red="ruff check .\nmypy")
        self.assertEqual(done.returncode, 1)
        tail = "\n".join(done.stdout.splitlines()[-40:])  # what a red job check hands to the dev
        for text in ("END of run --frozen --no-sync ruff check .", "END of run --frozen --no-sync mypy", "steps red: lint types"):
            self.assertIn(text, tail)
        calls = self.calls.read_text(encoding="utf-8")
        self.assertEqual([step for step, call in STEP_CALLS.items() if call not in calls], [])
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.startswith("tmp")], [])

    def test_green_steps_exit_zero(self):
        done = self.dev_sh("quick")
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)

    def test_the_check_at_a_commit_sees_a_fault_of_the_docs(self):
        for step in ("stale", "public"):
            with self.subTest(step):
                self.assertEqual(self.dev_sh("quick", red=STEP_CALLS[step]).returncode, 1)

    def test_fix_with_files_runs_on_the_python_ones(self):
        self.assertEqual(self.dev_sh("fix", "a.py", "notes.md").returncode, 0)
        calls = self.calls.read_text(encoding="utf-8").splitlines()
        self.assertEqual(calls, [f"uv run --frozen --no-sync {c}" for c in ("ruff check --fix --unfixable F401 a.py", "ruff format a.py")])
        self.assertEqual(self.dev_sh("fix", "notes.md").returncode, 0)
        self.assertEqual(self.calls.read_text(encoding="utf-8").splitlines(), calls)


if __name__ == "__main__":
    unittest.main()
