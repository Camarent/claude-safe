"""scripts/pipeline_auto.py: auto permission mode for cs-wave, same flags as the base set except the permission mode; no literal flag or env name in the script."""

import os
import subprocess
import sys
import unittest
from unittest import mock

TESTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS))
sys.path.insert(0, TESTS)
from repo_layout import pipeline_src, repo_root

ROOT = repo_root(__file__)
sys.path.insert(0, os.path.join(pipeline_src(__file__), "tools"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import pipeline_auto
from pipeline.configuration import (
    ENV_CLAUDE_FLAGS,
    NO_TERMINAL_NOTE,
    PERMISSION_MODE_AUTO,
    PERMISSION_MODE_DEFAULT,
    PERMISSION_MODE_FLAG,
)

SCRIPT_SOURCE = os.path.join(ROOT, "scripts", "pipeline_auto.py")


class AutoFlagsTests(unittest.TestCase):
    def test_mode_is_auto_not_accept_edits(self):
        flags = pipeline_auto.auto_flags()
        self.assertIn(f"{PERMISSION_MODE_FLAG} {PERMISSION_MODE_AUTO}", flags)
        self.assertNotIn(PERMISSION_MODE_DEFAULT, flags)

    def test_only_the_mode_changes_the_flag_prefix(self):
        flags = pipeline_auto.auto_flags()
        self.assertTrue(flags.startswith("--permission-mode auto --disable-slash-commands --strict-mcp-config "))
        self.assertNotIn("acceptEdits", flags)
        self.assertEqual(flags.count("--permission-mode"), 1)

    def test_allowlist_entries_survive_the_mode_switch(self):
        flags = pipeline_auto.auto_flags()
        self.assertIn("'Bash(cs-qrun *)'", flags)
        self.assertIn("'Bash(git *)'", flags)

    def test_base_without_default_mode_fails(self):
        with self.assertRaises(ValueError):
            pipeline_auto.auto_flags("--allowedTools Read")


class PlanTests(unittest.TestCase):
    def test_feature_call_sets_auto_flags_env(self):
        argv, env = pipeline_auto.plan(["feature", "--feature", "F"], {"KEEP": "1"})
        self.assertEqual(argv, [pipeline_auto.CS_WAVE, "feature", "--feature", "F"])
        self.assertIn(PERMISSION_MODE_AUTO, env[ENV_CLAUDE_FLAGS])
        self.assertNotIn(PERMISSION_MODE_DEFAULT, env[ENV_CLAUDE_FLAGS])
        self.assertEqual(env["KEEP"], "1")

    def test_run_stage_call(self):
        argv, _ = pipeline_auto.plan(["run", "--stage", "S"], {})
        self.assertEqual(argv, [pipeline_auto.CS_WAVE, "run", "--stage", "S"])

    def test_run_name_call_sets_auto_flags_env(self):
        argv, env = pipeline_auto.plan(["run", "NAME"], {"KEEP": "1"})
        self.assertEqual(argv, [pipeline_auto.CS_WAVE, "run", "NAME"])
        self.assertIn(PERMISSION_MODE_AUTO, env[ENV_CLAUDE_FLAGS])
        self.assertNotIn(PERMISSION_MODE_DEFAULT, env[ENV_CLAUDE_FLAGS])
        self.assertEqual(env["KEEP"], "1")

    def test_bad_first_word_rejected(self):
        with self.assertRaises(ValueError):
            pipeline_auto.plan(["rm", "-rf"], {})
        with self.assertRaises(ValueError):
            pipeline_auto.plan([], {})

    def test_environ_not_mutated(self):
        environ = {"A": "1"}
        pipeline_auto.plan(["feature"], environ)
        self.assertEqual(environ, {"A": "1"})


class MainTests(unittest.TestCase):
    def test_main_execs_cs_wave_with_auto_env(self):
        with mock.patch("os.execve") as execve:
            pipeline_auto.main(["run", "--stage", "S", "--no-fixer"], {})
        execve.assert_called_once()
        path, argv, env = execve.call_args.args
        self.assertEqual(path, pipeline_auto.CS_WAVE)
        self.assertEqual(argv, [pipeline_auto.CS_WAVE, "run", "--stage", "S", "--no-fixer"])
        self.assertIn(PERMISSION_MODE_AUTO, env[ENV_CLAUDE_FLAGS])

    def test_main_starts_no_fixer_of_its_own(self):
        with mock.patch("os.execve") as execve, mock.patch("subprocess.run") as run:
            pipeline_auto.main(["run", "NAME"], {})
        execve.assert_called_once()
        self.assertEqual(execve.call_args.args[1], [pipeline_auto.CS_WAVE, "run", "NAME"])
        run.assert_not_called()

    def test_main_bad_args_no_exec(self):
        with mock.patch("os.execve") as execve, mock.patch("sys.stderr"):
            code = pipeline_auto.main(["nope"], {})
        self.assertEqual(code, 2)
        execve.assert_not_called()

    def test_no_tty_prints_launch_note_before_exec(self):
        stdin, stdout, stderr = mock.Mock(), mock.Mock(), mock.Mock()
        stdin.isatty.return_value = False
        stdout.isatty.return_value = False
        calls = []
        stderr.write.side_effect = lambda text: calls.append("write")
        with (
            mock.patch("sys.stdin", stdin),
            mock.patch("sys.stdout", stdout),
            mock.patch("sys.stderr", stderr),
            mock.patch("os.execve", side_effect=lambda *a: calls.append("execve")) as execve,
        ):
            pipeline_auto.main(["run", "--stage", "S", "--no-fixer"], {})
        stderr.write.assert_called_once_with(NO_TERMINAL_NOTE)
        self.assertIn("run_in_background", NO_TERMINAL_NOTE)
        execve.assert_called_once()
        self.assertEqual(calls, ["write", "execve"])

    def test_closed_or_missing_stdin_still_execs(self):
        stdout, stderr = mock.Mock(), mock.Mock()
        stdout.isatty.return_value = False
        closed = mock.Mock()
        closed.isatty.side_effect = ValueError("I/O operation on closed file")
        for stdin in (None, closed):
            with (
                mock.patch("sys.stdin", stdin),
                mock.patch("sys.stdout", stdout),
                mock.patch("sys.stderr", stderr),
                mock.patch("os.execve") as execve,
            ):
                pipeline_auto.main(["run", "--stage", "S", "--no-fixer"], {})
            execve.assert_called_once()

    def test_tty_prints_nothing(self):
        stdin, stdout, stderr = mock.Mock(), mock.Mock(), mock.Mock()
        stdin.isatty.return_value = True
        stdout.isatty.return_value = True
        with (
            mock.patch("sys.stdin", stdin),
            mock.patch("sys.stdout", stdout),
            mock.patch("sys.stderr", stderr),
            mock.patch("os.execve"),
        ):
            pipeline_auto.main(["run", "--stage", "S", "--no-fixer"], {})
        stderr.write.assert_not_called()

    def test_exec_args_unchanged_with_no_tty(self):
        stdin, stdout = mock.Mock(), mock.Mock()
        stdin.isatty.return_value = False
        stdout.isatty.return_value = False
        with (
            mock.patch("sys.stdin", stdin),
            mock.patch("sys.stdout", stdout),
            mock.patch("sys.stderr"),
            mock.patch("os.execve") as execve,
        ):
            pipeline_auto.main(["feature", "--feature", "F", "--no-fixer"], {})
        path, argv, _env = execve.call_args.args
        self.assertEqual(path, pipeline_auto.CS_WAVE)
        self.assertEqual(argv, [pipeline_auto.CS_WAVE, "feature", "--feature", "F", "--no-fixer"])


class ColdStartTests(unittest.TestCase):
    def test_script_imports_the_pipeline_on_its_own(self):
        # a fresh isolated interpreter: the sys.path inserts of this test file cannot hide a wrong tools folder in the script
        done = subprocess.run([sys.executable, "-I", "-B", SCRIPT_SOURCE, "nope"], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("first argument must be one of", done.stderr)


class NoLiteralsTests(unittest.TestCase):
    def test_source_has_no_flag_or_env_literal(self):
        with open(SCRIPT_SOURCE, encoding="utf-8") as fh:
            src = fh.read()
        for literal in ("--permission-mode", "acceptEdits", '"auto"', "WAVE_CLAUDE_FLAGS", '"cs-wave"', '"bin"', '"feature"', '"run"'):
            self.assertNotIn(literal, src)


if __name__ == "__main__":
    unittest.main()
