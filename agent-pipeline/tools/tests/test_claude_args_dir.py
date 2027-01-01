"""claude_args: allowedTools and the ops rm pattern come from the run dir, not the process cwd."""

import ast
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude
from tests.support.tmpdirs import tracked_mkdtemp

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN_DIR_POSITION = 5  # claude_args(agent, model, effort, prompt, run_dir)


class RunDirTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        with open(os.path.join(self.d, "pipeline.local.json"), "w", encoding="utf-8") as f:
            json.dump({"allow": ["Bash(x validate *)"]}, f)

    def test_project_allow_reads_given_dir(self):
        self.assertEqual(claude.project_allow(self.d), ["--allowedTools", "Bash(x validate *)"])

    def allowed(self, **settings):
        Path(self.d, "pipeline.local.json").write_text(json.dumps(settings), encoding="utf-8")
        return [a for a in claude.claude_args("dev", None, None, "p", run_dir=self.d) if a.startswith("Bash(go")]

    def test_go_commands_are_allowed_in_a_go_repo_only(self):
        self.assertEqual(self.allowed(), [])
        Path(self.d, "go.mod").write_text("module example.com/x\n", encoding="utf-8")
        self.assertEqual(self.allowed(), ["Bash(go *)", "Bash(gofmt *)", "Bash(golangci-lint *)"])
        self.assertEqual(self.allowed(lang_allow={}), [])
        self.assertEqual(self.allowed(bash_allow=["git *"]), [])

    def test_a_value_that_is_no_list_of_patterns_allows_nothing(self):
        Path(self.d, "go.work").write_text("go 1.24\n", encoding="utf-8")
        for value in ({"go": "go *"}, {"go": ["go *", 1]}, {"go": [""]}, ["go *"]):
            with self.subTest(value), self.assertLogs("pipeline.guidelines", "WARNING"):
                self.assertEqual(self.allowed(lang_allow=value), [])

    def test_the_repo_below_the_workspace_decides(self):
        repo = Path(self.d, "app")
        repo.mkdir()
        (repo / "go.mod").write_text("module example.com/x\n", encoding="utf-8")
        self.assertEqual(len(self.allowed(repo="app")), 3)

    def test_claude_args_uses_run_dir_for_allow(self):
        args = claude.claude_args("dev", None, None, "p", run_dir=self.d)
        self.assertIn("Bash(x validate *)", args)

    def test_ops_rm_pattern_uses_run_dir(self):
        args = claude.claude_args("ops", None, None, "p", run_dir=self.d)
        self.assertIn(f"Bash(rm {self.d}/.work/*)", args)
        self.assertNotIn(f"Bash(rm {os.getcwd()}/.work/*)", args)

    def test_scratch_script_allow_for_stage_and_phase_dirs(self):
        stage, phase = f"{self.d}/.work/s/tmp", f"{self.d}/.work/feat/phases/03-x/tmp"
        for scratch in (stage, phase):
            args = claude.claude_args("dev", None, None, "p", run_dir=self.d, scratch=scratch)
            self.assertIn(f"Bash(python3 -I {scratch}/*)", args)
            self.assertIn("--allowedTools", args)
        args = claude.claude_args("dev", None, None, "p", run_dir=self.d, scratch=stage)
        self.assertNotIn(f"Bash(python3 -I {phase}/*)", args)  # no other dir
        self.assertEqual(claude.scratch_allow(None), ())

    def test_bash_allow_override_drops_scratch_allow(self):
        with open(os.path.join(self.d, "pipeline.local.json"), "w", encoding="utf-8") as f:
            json.dump({"bash_allow": ["ls *"]}, f)
        args = claude.claude_args("dev", None, None, "p", run_dir=self.d, scratch=f"{self.d}/.work/s/tmp")
        self.assertFalse(any("python3 -I" in a and ".work" in a for a in args))

    def test_plan_dry_run_started_elsewhere_takes_the_allow_list_of_dir(self):
        other = tracked_mkdtemp()
        with open(os.path.join(other, "pipeline.local.json"), "w", encoding="utf-8") as f:
            json.dump({"allow": ["Bash(other-project *)"]}, f)
        cmd = [sys.executable, "-I", os.path.join(TOOLS, "plan.py"), "run", "--feature", "f", "--prompt", "goal", "--dir", self.d, "--dry-run"]
        out = subprocess.run(cmd, cwd=other, capture_output=True, text=True, check=False)
        self.assertIn("Bash(x validate *)", out.stdout, out.stderr)
        self.assertNotIn("other-project", out.stdout)

    def test_every_pipeline_call_names_the_run_dir(self):
        missing = []
        for path in sorted(Path(TOOLS, "pipeline").glob("*.py")):
            calls = [n for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(n, ast.Call)]
            for call in calls:
                called = getattr(call.func, "attr", getattr(call.func, "id", ""))
                if called == "claude_args" and len(call.args) < RUN_DIR_POSITION and not any(k.arg == "run_dir" for k in call.keywords):
                    missing.append(f"{path.name}:{call.lineno}")
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
