"""Quickstart: the no-model steps of the 'Quickstart on a fresh project' section of agent-pipeline/README.md, run on a fresh git repo.

The steps run through this repo's tools with HOME in a temp dir. The settings block is taken from the readme, so the test
fails when the readme and the tools disagree. The plan run and the driver run call models, so the test runs the stage
init, one task, the plan check and the dry run of the wave driver in their place."""

import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
README = TOOLS.parent / "README.md"
STAGE = "quick"
SECTION = re.compile(r"^## Quickstart on a fresh project\n(.*?)^## ", re.M | re.S)
GIT_TIMEOUT = 120  # seconds: one git call on the fresh repo
TOOL_TIMEOUT = 300  # seconds: one pipeline tool call, the wave driver dry run included
JSON_BLOCK = re.compile(r"^[ \t]*```json\n(.*?)\n[ \t]*```", re.M | re.S)  # the fence sits under a numbered step, so it is indented

# A tool file runs as __main__ from a `-I` child: the child puts the tools dir on sys.path first, as the console scripts do.
BOOT = "import runpy, sys; sys.path.insert(0, sys.argv[1]); sys.argv = sys.argv[2:]; runpy.run_module(sys.argv[0], run_name='__main__', alter_sys=True)"


def quickstart_settings() -> str:
    """-> the JSON text of the settings block in the Quickstart section of the readme."""
    section = SECTION.search(README.read_text(encoding="utf-8"))
    block = JSON_BLOCK.search(section.group(1)) if section else None
    if block is None:
        raise ValueError("agent-pipeline/README.md: the Quickstart section has no json block")
    return textwrap.dedent(block.group(1))


def quickstart_text() -> str:
    """-> the text of the Quickstart section of the readme."""
    section = SECTION.search(README.read_text(encoding="utf-8"))
    if section is None:
        raise ValueError("agent-pipeline/README.md: no Quickstart section")
    return section.group(1)


class QuickstartTextTest(unittest.TestCase):
    def test_plan_check_step_uses_stage_flag(self):
        # the plan run writes one stage folder with no Plan.md, so `--feature` fails on it
        text = quickstart_text()
        self.assertIn("cs-plan check --stage F", text)
        self.assertNotIn("cs-plan check --feature F", text)

    def test_placeholder_gate_note_names_pytest_requirement(self):
        # the placeholder gate runs `python3 -m pytest`; the readme says what to do when pytest is missing
        self.assertIn("No module named pytest", quickstart_text())

    def test_goal_step_names_test_command(self):
        # the planner writes a Test line from the goal; without the gate cmd in the goal it cannot write one that runs
        self.assertIn("the test command in the goal (the `cmd` of a check in `pipeline.json`)", quickstart_text())

    def test_run_step_names_run_without_lead_session(self):
        # a run with no lead session starts `cs-wave run F` from the project root
        self.assertIn("With no lead session, run `cs-wave run F` from the project root.", quickstart_text())


class QuickstartTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.join(tmp.name, "home")
        self.repo = os.path.join(tmp.name, "repo")
        os.makedirs(self.home)
        os.makedirs(self.repo)
        self.env = {
            "HOME": self.home,
            "PATH": os.environ.get("PATH", ""),
            "GIT_AUTHOR_NAME": "quickstart",
            "GIT_AUTHOR_EMAIL": "quickstart@example.invalid",
            "GIT_COMMITTER_NAME": "quickstart",
            "GIT_COMMITTER_EMAIL": "quickstart@example.invalid",
            "TZ": "UTC",
        }

    def git(self, *args):
        return subprocess.run(["git", "-C", self.repo, *args], env=self.env, capture_output=True, text=True, timeout=GIT_TIMEOUT, check=False)

    def tool(self, module, *args):
        """-> the finished child of one tool call, run from the fresh repo."""
        return subprocess.run(
            [sys.executable, "-I", "-c", BOOT, str(TOOLS), module, *args],
            cwd=self.repo,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=TOOL_TIMEOUT,
            check=False,
        )

    def ok(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stdout[-800:] + proc.stderr[-800:])
        return proc

    def test_quickstart_no_model_steps_exit_0(self):
        self.git("init", "-q")
        Path(self.repo, "app.py").write_text("print('hi')\n", encoding="utf-8")
        Path(self.repo, "test_app.py").write_text("def test_app():\n    assert True\n", encoding="utf-8")
        self.ok(self.git("add", "app.py", "test_app.py"))
        self.ok(self.git("commit", "-q", "-m", "init"))

        # step 2: the check lists what is missing and exits 1 (nothing is written by it)
        check = self.tool("pipeline.prepare_repo", "--check", "--dir", self.repo)
        self.assertEqual(check.returncode, 1, check.stdout)

        # step 3: the write run
        self.ok(self.tool("pipeline.prepare_repo", "--dir", self.repo))

        # step 4: the settings block from the readme parses, then the check exits 0
        Path(self.repo, "pipeline.json").write_text(quickstart_settings(), encoding="utf-8")
        json.loads(quickstart_settings())
        self.ok(self.tool("pipeline.prepare_repo", "--check", "--dir", self.repo))

        # step 5: commit the ignore file; the tree is clean again
        self.ok(self.git("add", ".gitignore"))
        self.ok(self.git("commit", "-q", "-m", "chore: prepare repo for the pipeline"))
        self.assertEqual(self.git("status", "--porcelain").stdout, "")

        # stand-in for steps 6-7 (prompt and plan run, which call a model): stage init, one task, plan check
        self.ok(self.tool("plan", "stage-init", "--stage", STAGE, "--goal", "quickstart check", "--dir", self.repo))
        self.ok(
            self.tool(
                "plan",
                "task",
                "--stage",
                STAGE,
                "--id",
                "1",
                "--title",
                "print a greeting",
                "--paths",
                "app.py",
                "--test",
                "python3 -m pytest test_app.py -q",  # one test file: a task line must not run the full gate command
                "--done",
                "app.py prints hi",
                "--dir",
                self.repo,
            )
        )
        self.ok(self.tool("plan", "check", "--stage", STAGE, "--dir", self.repo))

        # step 8 without the model: the dry run of the wave driver
        self.ok(self.tool("wave", "run", "--stage", STAGE, "--dir", self.repo, "--dry-run"))

    def test_python_repo_without_manifest_ignores_pycache(self):
        # a repo with only app.py and test_app.py has no pyproject: the python `*.py` marker still gives __pycache__/,
        # or the first test run leaves an untracked folder that stops the merge
        self.git("init", "-q")
        Path(self.repo, "app.py").write_text("print('hi')\n", encoding="utf-8")
        self.ok(self.tool("pipeline.prepare_repo", "--dir", self.repo))
        self.assertIn("__pycache__/", Path(self.repo, ".gitignore").read_text(encoding="utf-8").splitlines())


if __name__ == "__main__":
    unittest.main()
