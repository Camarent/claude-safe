import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS))
import cmd_guard
import write_guard
from pipeline import cmdindex
from pipeline.configuration import ENV_GUARD_WORKTREE

SETTINGS = TOOLS.parent / "settings.json"
BLOCKED = 2  # the only hook exit code Claude Code treats as a block
# guard script -> a call it has nothing against; every guard hook of settings.json must be listed here
HEALTHY_CALLS = {
    "cmd_guard": {"tool_name": "Bash", "tool_input": {"command": "ls"}},
    "review_guard": {"tool_name": "Bash", "tool_input": {"command": "ls"}},
    "write_guard": {"tool_name": "Write", "tool_input": {"file_path": "/nowhere/f", "content": "x"}},
    "model_guard": {"tool_name": "Agent", "tool_input": {"subagent_type": "dev", "model": "haiku", "prompt": "x"}},
}
BREAKS = {
    "syntax error": "def broken(:\n",
    "error at import": "raise RuntimeError('boom')\n",
    "other exit code": "raise SystemExit(3)\n",
    "killed": "import os, signal\nos.kill(os.getpid(), signal.SIGKILL)\n",
}


def bash_payload(cmd):
    return json.dumps({"tool_input": {"command": cmd}})


class CmdGuardFailClosedTest(unittest.TestCase):
    def run_main(self, stdin_text):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(stdin_text)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cmd_guard.main()
        return code, out.getvalue(), err.getvalue()

    def test_unexpected_exception_denies_with_exit_2(self):
        # C1: cmd_guard is always active (no guard env), so an unexpected exception denies
        with mock.patch.object(cmd_guard, "verdict_rule", side_effect=RuntimeError("boom")):
            code, out, err = self.run_main(bash_payload("ls"))
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("boom", err)
        self.assertIn("denied", err)

    def test_import_failure_still_denies(self):
        # C4: the ImportError path keeps denying every Bash command
        with mock.patch.object(cmd_guard, "IMPORT_FAILURE", "cmd_guard: cannot import"):
            code, out, _ = self.run_main(bash_payload("ls"))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")


class WriteGuardFailClosedTest(unittest.TestCase):
    def test_unexpected_exception_denies_with_exit_2_when_guard_active(self):
        # C2: guard active (worktree env set), an unexpected exception denies the write
        err = io.StringIO()
        with (
            mock.patch.dict(os.environ, {ENV_GUARD_WORKTREE: "/wt"}),
            mock.patch.object(write_guard, "check", side_effect=RuntimeError("boom")),
            contextlib.redirect_stderr(err),
        ):
            code = write_guard.main()
        self.assertEqual(code, 2)
        self.assertIn("boom", err.getvalue())

    def test_unexpected_exception_keeps_old_exit_when_guard_inactive(self):
        # C3: decoy, guard env not set: the exception propagates as before
        with mock.patch.dict(os.environ), mock.patch.object(write_guard, "check", side_effect=RuntimeError("boom")):
            os.environ.pop(ENV_GUARD_WORKTREE, None)
            with self.assertRaises(RuntimeError):
                write_guard.main()


class GuardHookTest(unittest.TestCase):
    """Each guard as Claude Code runs it: the settings.json hook command, the generated wrapper and the script, in a temp copy of the home."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name, "home")
        shutil.copytree(TOOLS, self.home / "tools", ignore=shutil.ignore_patterns("tests", "__pycache__"))
        shutil.copy(TOOLS.parent / cmdindex.INDEX_NAME, self.home)
        cmdindex.gen_bin(str(self.home))
        commands = cmdindex.hook_commands(json.loads(SETTINGS.read_text(encoding="utf-8")))
        self.hooks = {c.split()[2].removeprefix("cs-").replace("-", "_"): c for c in commands if "-guard" in c}

    def run_hook(self, guard, stdin_text, path=None):
        """-> the finished hook process; PATH holds the copied wrappers before PATH (default: the real one)."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("PIPELINE_")}
        env |= {"HOME": str(self.home), "PYTHONDONTWRITEBYTECODE": "1", "PATH": f"{self.home / 'bin'}{os.pathsep}{path or os.environ['PATH']}"}
        return subprocess.run(
            ["/bin/sh", "-c", self.hooks[guard]], input=stdin_text, env=env, cwd=self.home, capture_output=True, text=True, timeout=60, check=False
        )

    def test_every_guard_hook_is_covered(self):
        self.assertEqual(set(self.hooks), set(HEALTHY_CALLS))

    def test_a_healthy_guard_allows_silently(self):
        for guard, call in HEALTHY_CALLS.items():
            with self.subTest(guard):
                done = self.run_hook(guard, json.dumps(call))
                self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def test_a_deny_decision_passes_through(self):
        done = self.run_hook("model_guard", json.dumps({"tool_name": "Agent", "tool_input": {"subagent_type": "dev", "prompt": "x"}}))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_a_broken_guard_script_blocks(self):
        for guard, call in HEALTHY_CALLS.items():
            for name, text in BREAKS.items():
                with self.subTest(guard=guard, broken=name):
                    (self.home / "tools" / f"{guard}.py").write_text(text, encoding="utf-8")
                    done = self.run_hook(guard, json.dumps(call))
                    self.assertEqual(done.returncode, BLOCKED, done.stderr)
                    self.assertIn("denied", done.stderr)

    def test_a_broken_module_of_the_pipeline_blocks(self):
        (self.home / "tools" / "pipeline" / "configuration" / "__init__.py").write_text(BREAKS["syntax error"], encoding="utf-8")
        for guard in ("cmd_guard", "review_guard", "write_guard"):  # model_guard imports no pipeline module
            with self.subTest(guard):
                self.assertEqual(self.run_hook(guard, json.dumps(HEALTHY_CALLS[guard])).returncode, BLOCKED)

    def test_a_missing_interpreter_blocks(self):
        tools = self.home / "sh-only"
        tools.mkdir()
        for name in ("dirname", "readlink"):
            (tools / name).symlink_to(shutil.which(name) or self.fail(f"{name} not found"))
        for guard, call in HEALTHY_CALLS.items():
            with self.subTest(guard):
                self.assertEqual(self.run_hook(guard, json.dumps(call), path=str(tools)).returncode, BLOCKED)

    def test_input_that_cannot_be_read_blocks_in_the_always_active_guards(self):
        for guard in ("cmd_guard", "model_guard"):
            for text in ("", "not json", "[]", json.dumps({"tool_input": []}), json.dumps({"tool_input": {"command": 5, "model": 5}})):
                with self.subTest(guard=guard, text=text):
                    self.assertEqual(self.run_hook(guard, text).returncode, BLOCKED)


if __name__ == "__main__":
    unittest.main()
