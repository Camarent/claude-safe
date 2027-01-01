"""The tools that read pipeline.json without the loader read its keys, and each start command stops on a wrong file with the error alone."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import qrun
from pipeline import affected, prepare_checks, prepare_repo
from pipeline.configuration import ENV_AGENT_SESSION
from search.ctx_config import indexed_repos

CHECK = {"name": "unit", "cmd": "sh unit.sh"}


class FolderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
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

    def test_the_code_index_covers_the_repo_and_the_ones_nested_in_it(self):
        self.write({"nested_repos": {"dir": "sub/"}})
        for repo in (self.root, os.path.join(self.root, "sub", "one")):
            subprocess.run(["git", "init", "-q", repo], check=True)
        self.assertEqual(indexed_repos(self.root), [self.root, os.path.join(self.root, "sub", "one")])

    def test_affected_sees_the_test_runner_in_test_files(self):
        self.write({"test_files": {"*.py": "scripts/dev.sh test {files}"}})
        self.assertTrue(affected._flat_runner(self.root))
        self.write({"test_files": {"*.py": "pytest {files}"}})
        self.assertFalse(affected._flat_runner(self.root))

    def test_prepare_checks_read_the_new_keys(self):
        self.write({"checks": {"task": [CHECK, {"name": "links", "cmd": "no-such-program-here x"}]}})
        self.assertEqual(prepare_checks.gates_missing(self.root), [])
        self.assertIn("`no-such-program-here`", prepare_checks.docs_links_missing(self.root)[0])
        self.write({"setup": ["true"], "release": {"version_files": [{"path": "VERSION", "pattern": "(?P<version>.+)"}]}})
        self.assertIn("'VERSION' is not a file", prepare_checks.release_problems(self.root)[0])

    def test_prepare_repo_adds_the_formatter_when_the_file_has_none(self):
        with mock.patch.object(prepare_repo, "_format_cmd", return_value="make fmt"):
            for before, added in (
                ({"checks": {"task": [CHECK]}}, {"format": "make fmt"}),
                ({"format": "fix {files}"}, {}),
            ):
                with self.subTest(before):
                    self.write(before)
                    prepare_repo._dev_format(self.root, False)
                    self.assertEqual(json.loads(self.text()), {**before, **added})


class WrongFileTest(FolderTest):
    def test_each_start_command_gives_the_message_and_no_traceback(self):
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
            ("pipeline/prepare_repo.py", ["--check"], 2),
        ):
            for data, words in (
                ({"limits": {"command_s": "60"}}, "pipeline.json: `limits.command_s` must be a number of seconds above 0"),
                ({"gates": [CHECK]}, "pipeline.json: `gates` is now `checks.task`"),
            ):
                self.write(data)
                with self.subTest(script=script, args=args, data=data):
                    cmd = [sys.executable, os.path.join(TOOLS, script), *args, "--dir", self.root]
                    done = subprocess.run(cmd, cwd=self.root, env=env, capture_output=True, text=True, check=False, timeout=60)
                    self.assertEqual(done.returncode, code, done.stderr)
                    self.assertIn(words, done.stderr)
                    self.assertNotIn("Traceback", done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
