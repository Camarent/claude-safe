"""`cs-plan check` refuses a Test line that cannot run as written: a shell operator, a glob nothing expands, a command that does not exist."""

import os
import subprocess
import sys
import unittest
from pathlib import Path

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from tests.support.gitrepo import fresh_repo, git
from tests.support.tmpdirs import tracked_mkdtemp

TASK = """# task-1
Predicted paths: a.py, tests/test_a.py
Affected tests: none
Goal: change alpha
Covers: none
Pattern: a.py alpha
Test: {test}
Done when:
- C1 alpha returns 2, proven by tests/test_a.py
turns: 5
"""
FILES = {
    ".gitignore": ".work/\n",
    "a.py": "def alpha():\n    return 1\n",
    "tests/test_a.py": "def test_a():\n    assert 1\n",
    "scripts/dev.sh": "#!/bin/bash\n",
}
RUN = "cs-qrun -- scripts/dev.sh pytest tests/"


class TestLineRunsAsWritten(unittest.TestCase):
    def setUp(self):
        self.repo = fresh_repo(f"{tracked_mkdtemp()}/r", "master")
        for rel, text in FILES.items():
            path = Path(self.repo, rel)
            path.parent.mkdir(exist_ok=True)
            path.write_text(text, encoding="utf-8")
        Path(self.repo, "scripts", "dev.sh").chmod(0o755)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "base")
        self.stage = Path(self.repo, ".work", "s")
        self.stage.mkdir(parents=True)
        (self.stage / "TASKS.md").write_text("# s\nGraph: depends\nflags: no-merge\n\n- task-1 thing - review: task\n", encoding="utf-8")

    def problems(self, test):
        """-> the lines of a real `plan.py check` that name the Test line TEST or its kind of fault."""
        (self.stage / "task-1.md").write_text(TASK.format(test=test), encoding="utf-8")
        cmd = [sys.executable, "-I", os.path.join(TOOLS, "plan.py"), "check", "--stage", "s", "--dir", str(self.repo)]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
        found = [ln for ln in (p.stdout + p.stderr).splitlines() if any(k in ln for k in ("test-chain:", "qrun-glob:", "sessioncmd:", "Test"))]
        self.assertTrue(p.returncode or not found, p.stdout + p.stderr)
        return found

    def test_a_line_that_cannot_run_as_written_is_refused(self):
        for case, test in (
            ("shell operator", "cs-qrun -- a && b"),
            ("pipe", RUN + "test_a.py | tail"),
            ("unexpanded glob", RUN + "test_*.py"),
            ("missing command", "cs-qrun -- nosuchcmd-xyz tests/test_a.py"),
            ("missing script", "cs-qrun -- scripts/nosuch.sh tests/test_a.py"),
        ):
            with self.subTest(case=case):
                self.assertTrue(self.problems(test))

    def test_a_line_that_runs_is_accepted(self):
        self.assertEqual(self.problems(RUN + "test_a.py"), [])


if __name__ == "__main__":
    unittest.main()
