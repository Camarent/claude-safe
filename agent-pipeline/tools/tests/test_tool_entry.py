"""A wrong pipeline.json ends every tool with its error lines and exit code 2, and with a verdict where the driver reads one; never with a traceback."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS))
from pipeline.configuration import ENV_OVERRIDES
from pipeline.configuration.errors import ConfigError
from pipeline.tool_entry import exit_code

LINES = ("pipeline.json: `gates` is now `checks.task`", "pipeline.json: `max_tasks` is set by the pipeline itself; delete it")
STAGE = ("--stage", "s")
WITH_VERDICT = (  # the driver reads a verdict line from these
    ("audit/taskgates.py", *STAGE, "--task", "task-1"),
    ("audit/qualityrun.py", *STAGE, "--task", "task-1"),
    ("audit/scans.py", *STAGE),
    ("merge_wave.py", *STAGE, "--tasks", "task-1"),
    ("pr_steps.py", "landed", *STAGE, "--name", "s"),
    ("testrun.py", *STAGE, "--task", "task-1"),
)
WITHOUT = (("run_summary.py", *STAGE),)


class WrongSettingsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        Path(self.dir, "pipeline.json").write_text('{"gates": [], "max_tasks": 3}', encoding="utf-8")
        stage = Path(self.dir, ".work", "s")
        stage.mkdir(parents=True)
        (stage / "task-1.md").write_text("Test: true\n", encoding="utf-8")

    def run_tool(self, script, *args):
        env = {k: v for k, v in os.environ.items() if k != ENV_OVERRIDES}
        argv = [sys.executable, "-I", str(TOOLS / script), *args, "--dir", self.dir]
        return subprocess.run(argv, cwd=self.dir, env=env, capture_output=True, text=True, timeout=60, check=False)

    def test_each_tool_names_the_keys_and_exits_2(self):
        for (script, *args), verdict in [*((t, True) for t in WITH_VERDICT), *((t, False) for t in WITHOUT)]:
            with self.subTest(script):
                r = self.run_tool(script, *args)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertNotIn("Traceback", r.stderr)
                for line in LINES:
                    self.assertIn(line, r.stderr)
                self.assertEqual(r.stdout, "VERDICT: BLOCKED\nwrong settings: nothing was run\n" if verdict else "")

    def test_prepare_repo_tells_a_wrong_file_from_a_missing_entry(self):
        subprocess.run(["git", "init", "-q", self.dir], check=True, capture_output=True)
        wrong = self.run_tool("pipeline/prepare_repo.py", "--check")
        self.assertEqual((wrong.returncode, "Traceback" in wrong.stderr), (2, False), wrong.stderr)
        Path(self.dir, "pipeline.json").write_text("{}", encoding="utf-8")
        missing = self.run_tool("pipeline/prepare_repo.py", "--check")
        self.assertEqual(missing.returncode, 1, missing.stderr)
        self.assertIn("missing: ", missing.stdout)


class ExitCodeTest(unittest.TestCase):
    def test_a_run_without_a_settings_error_keeps_its_code(self):
        codes: tuple[int | None, ...] = (0, 1, None)
        for code in codes:
            self.assertEqual(exit_code("t", mock.Mock(return_value=code)), code)

    def test_another_error_is_not_hidden(self):
        with self.assertRaises(KeyError):
            exit_code("t", mock.Mock(side_effect=KeyError("x")))

    def test_the_lines_go_to_stderr(self):
        def wrong():
            raise ConfigError("pipeline.json: x\npipeline.json: y")

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(exit_code("t", wrong), 2)
        self.assertEqual((out.getvalue(), err.getvalue()), ("", "t: pipeline.json: x\npipeline.json: y\n"))


if __name__ == "__main__":
    unittest.main()
