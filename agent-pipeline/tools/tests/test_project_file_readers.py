"""The tools that read pipeline.json without the loader understand a file in the new form, and the start commands name its old settings."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import cmd_guard
import qrun
from pipeline import affected, cli_plan, cli_wave, prepare_checks, prepare_repo, settings_notice
from pipeline.configuration import ENV_AGENT_SESSION
from search.ctx_config import ctx_config

CHECK = {"name": "unit", "cmd": "sh unit.sh"}


class FolderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        told: Any = mock.patch.object(settings_notice, "_TOLD", set())
        told.start()
        self.addCleanup(told.stop)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(ENV_AGENT_SESSION, None)

    def write(self, data, name="pipeline.json"):
        Path(self.root, name).write_text(json.dumps(data), encoding="utf-8")

    def text(self):
        return Path(self.root, "pipeline.json").read_text(encoding="utf-8")


class ReadersTest(FolderTest):
    def test_qrun_gives_a_command_the_variables_of_env(self):
        self.write({"env": {"APP_TEST_CONFIG": "conf/test.toml"}})
        cmd = [
            sys.executable,
            os.path.join(TOOLS, "qrun.py"),
            "--",
            sys.executable,
            "-c",
            "import os; print('got', os.environ['APP_TEST_CONFIG']); raise SystemExit(3)",
        ]
        done = subprocess.run(cmd, cwd=self.root, capture_output=True, text=True, check=False, timeout=60)
        self.assertIn(f"got {self.root}/conf/test.toml", done.stdout + done.stderr)

    def test_qrun_runs_nothing_on_a_wrong_file(self):
        ran = Path(self.root, "ran")
        for data in ({"limits": {"command_s": "60"}, "env": {"FOO": "b"}}, {"Env": {"FOO": "b"}}):
            self.write(data)
            with self.subTest(data), contextlib.chdir(self.root), contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(qrun.main(["--", "touch", str(ran)]), 2)
            self.assertRegex(err.getvalue(), r"^qrun: nothing was run: pipeline\.json: `(limits\.command_s|Env)`")
        self.assertFalse(ran.exists())

    def test_qrun_runs_nothing_on_a_file_that_is_not_valid_json(self):
        ran = Path(self.root, "ran")
        Path(self.root, "pipeline.json").write_text('{"env": {"FOO": "b"},}', encoding="utf-8")
        with contextlib.chdir(self.root), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(qrun.main(["--", "touch", str(ran)]), 2)
        self.assertIn(f"qrun: nothing was run: {self.root}/pipeline.json: not valid JSON", err.getvalue())
        self.assertFalse(ran.exists())

    def test_qrun_makes_only_a_path_absolute(self):
        self.write({"env": {"QT_WORD": "plain", "QT_PATH": "conf/a.toml", "QT_URL": "http://host/x", "QT_HERE": "."}})
        with contextlib.chdir(self.root):
            self.assertEqual(qrun._test_env(), {"QT_WORD": "plain", "QT_PATH": f"{self.root}/conf/a.toml", "QT_URL": "http://host/x", "QT_HERE": self.root})

    def test_cmd_guard_reads_the_runners_of_a_mixed_file(self):
        self.write({"checks": {"task": [CHECK]}, "test_runners": ["zig test"]})
        os.environ[cmd_guard.ENV_PROJECT_DIR] = self.root
        self.assertEqual(cmd_guard.load_runners(), ("zig test",))

    def test_cmd_guard_keeps_its_default_runners_on_a_wrong_file(self):
        self.write({"checks": [], "test_runners": ["zig test"]})
        os.environ[cmd_guard.ENV_PROJECT_DIR] = self.root
        self.assertIn(r"(?:\S*/)?ctest", cmd_guard.load_runners())

    def test_ctx_config_reads_the_context_of_a_mixed_file(self):
        self.write({"nested_repos": {"dir": "sub/"}, "context": {"index": ["sub/*"]}})
        self.assertEqual(ctx_config(self.root)["index"], ["sub/*"])

    def test_affected_sees_the_test_runner_in_test_files(self):
        self.write({"test_files": {"*.py": "scripts/dev.sh test {files}"}})
        self.assertTrue(affected._flat_runner(self.root))
        self.write({"test_files": {"*.py": "pytest {files}"}})
        self.assertFalse(affected._flat_runner(self.root))

    def test_prepare_checks_read_the_new_keys(self):
        self.write({"checks": {"task": [CHECK, {"name": "links", "cmd": "no-such-program-here x"}]}})
        self.assertFalse(prepare_checks.worktrees_missing(self.root))
        self.assertEqual(prepare_checks.gates_missing(self.root), [])
        self.assertIn("`no-such-program-here`", prepare_checks.docs_links_missing(self.root)[0])
        self.write({"setup": ["true"], "release": {"version_files": [{"path": "VERSION", "pattern": "(?P<version>.+)"}]}})
        self.assertIn("'VERSION' is not a file", prepare_checks.release_problems(self.root)[0])

    def test_prepare_repo_adds_the_formatter_under_the_name_of_the_files_form(self):
        with mock.patch.object(prepare_repo, "_format_cmd", return_value="make fmt"):
            for before, added in (
                ({"checks": {"task": [CHECK]}}, {"format": "make fmt"}),
                ({"gates": [CHECK]}, {"dev_format_cmd": "make fmt"}),
                ({"format": "fix {files}"}, {}),
            ):
                with self.subTest(before):
                    self.write(before)
                    prepare_repo._dev_format(self.root, False)
                    self.assertEqual(json.loads(self.text()), {**before, **added})


class MigrateTest(FolderTest):
    def migrate(self):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            code = prepare_repo.main(["--dir", self.root, "--migrate"])
        return code, out.getvalue(), err.getvalue()

    def test_it_prints_the_new_form_and_writes_nothing(self):
        self.write({"worktrees": True, "gates": [CHECK], "worktree_setup": ["a"], "acceptance_prep": ["a", "b"], "prereview": True})
        before = self.text()
        code, out, err = self.migrate()
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {"setup": ["a"], "build": ["a", "b"], "checks": {"task": [CHECK]}, "prereview": True})
        self.assertIn("pipeline.json: `prereview` will be removed; keep it until then", err)
        self.assertIn("`build` repeats `setup`", err)
        self.assertEqual((self.text(), os.listdir(self.root)), (before, ["pipeline.json"]))

    def test_it_names_what_it_leaves_out(self):
        self.write({"gates": [CHECK], "checks": {"task": [CHECK]}, "env": {"A": "private"}, "test_env": {"A": "private"}, "artifacts": {}})
        _, out, err = self.migrate()
        self.assertEqual(json.loads(out), {"env": {"A": "private"}, "checks": {"task": [CHECK]}})
        for name in ("gates", "test_env", "artifacts"):
            self.assertIn(f"pipeline.json: left out: `{name}`, because ", err)
        self.assertNotIn("private", err)

    def test_an_agent_session_gets_no_output(self):
        self.write({"env": {"A": "private"}})
        os.environ[ENV_AGENT_SESSION] = "1"
        code, out, err = self.migrate()
        self.assertEqual((code, out), (2, ""))
        self.assertIn("run it in your own shell", err)
        self.assertNotIn("private", err)

    def test_a_file_it_cannot_read_gives_an_error_and_no_output(self):
        for text in ("", "{", "[]", '{"checks": []}'):
            with self.subTest(text):
                Path(self.root, "pipeline.json").write_text(text, encoding="utf-8")
                code, out, err = self.migrate()
                self.assertEqual((code, out), (1, ""))
                self.assertTrue(err.startswith("pipeline.json: "), err)


class WrongFileTest(FolderTest):
    def test_each_start_command_gives_the_message_and_no_traceback(self):
        self.write({"limits": {"command_s": "60"}})
        stage = Path(self.root, ".work", "f")
        stage.mkdir(parents=True)
        (stage / "TASKS.md").write_text("# f\n\n## Tasks\n", encoding="utf-8")
        Path(self.root, "p.md").write_text("goal\n", encoding="utf-8")
        env = {**os.environ, "HOME": self.root}
        subprocess.run(["git", "init", "-q", self.root], check=True, env=env)
        for script, args, code in (
            ("plan.py", ["check", "--stage", "f"], 2),
            ("plan.py", ["run", "--feature", "g", "--prompt-file", "p.md", "--dry-run", "--allow-dirty"], 2),
            ("wave.py", ["run", "f", "--dry-run"], 2),
            ("wave.py", ["run", "f"], 2),
            ("pipeline/prepare_repo.py", ["--check"], 1),
        ):
            with self.subTest(script=script, args=args):
                cmd = [sys.executable, os.path.join(TOOLS, script), *args, "--dir", self.root]
                done = subprocess.run(cmd, cwd=self.root, env=env, capture_output=True, text=True, check=False, timeout=60)
                self.assertEqual(done.returncode, code, done.stderr)
                self.assertIn("pipeline.json: `limits.command_s` must be a number of seconds above 0", done.stderr)
                self.assertNotIn("Traceback", done.stdout + done.stderr)


class NoticeTest(FolderTest):
    def told(self, call):
        with contextlib.redirect_stderr(io.StringIO()) as err, contextlib.redirect_stdout(io.StringIO()):
            code = call()
        return code, [line for line in err.getvalue().splitlines() if line.startswith("pipeline.")]

    def test_each_source_is_named_and_told_once(self):
        self.write({"gates": [CHECK]})
        self.write({"gate_heavy": True}, "pipeline.local.json")
        expected = ["pipeline.json: `gates` is now `checks.task`", "pipeline.local.json: `gate_heavy` will be removed; keep it until then"]
        self.assertEqual(self.told(lambda: settings_notice.tell(self.root, {}))[1], expected)
        self.assertEqual(self.told(lambda: settings_notice.tell(self.root, {}))[1], [])

    def test_an_agent_session_and_a_broken_file_get_no_line(self):
        self.write({"gates": []})
        self.assertEqual(self.told(lambda: settings_notice.tell(self.root, {ENV_AGENT_SESSION: "1"}))[1], [])
        Path(self.root, "pipeline.json").write_bytes(b"\xff{")
        self.assertEqual(self.told(lambda: settings_notice.tell(self.root, {}))[1], [])

    def test_plan_check_prints_the_lines_and_keeps_its_exit_code(self):
        stage = Path(self.root, ".work", "f")
        stage.mkdir(parents=True)
        (stage / "TASKS.md").write_text("# f\n\n## Tasks\n", encoding="utf-8")
        codes = []
        for data in ({"max_tasks": 30}, {}):
            self.write(data)
            code, lines = self.told(lambda: cli_plan.main(["check", "--dir", self.root, "--stage", "f"]))
            codes.append(code)
            self.assertEqual(lines, ["pipeline.json: `max_tasks` becomes a pipeline constant; keep it until then"] if data else [])
        self.assertEqual(codes[0], codes[1])

    def test_plan_run_and_wave_run_print_the_lines(self):
        self.write({"max_tasks": 30})
        line = "pipeline.json: `max_tasks` becomes a pipeline constant; keep it until then"
        with mock.patch.object(cli_plan.plan_run_guard, "run_refusal", return_value="stop"):
            _, lines = self.told(lambda: cli_plan.main(["run", "--dir", self.root, "--feature", "f", "--prompt-file", "p", "--dry-run"]))
        self.assertEqual(lines, [line])
        settings_notice._TOLD.clear()
        with mock.patch.object(cli_wave, "cmd_run", return_value=7):
            code, lines = self.told(lambda: cli_wave.main(["run", "--dir", self.root, "--stage", "f/phases/01"]))
        self.assertEqual((code, lines), (7, [line]))


if __name__ == "__main__":
    unittest.main()
