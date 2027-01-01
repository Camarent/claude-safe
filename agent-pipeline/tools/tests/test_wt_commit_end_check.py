"""`wt.py commit` runs the project's dev_end_check_cmd after the commit: a red check hands its findings to the dev session, and the commit stays."""

import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import wt
from pipeline import worktree, worktree_merge
from pipeline.configuration import DEV_END_CHECK_CMD_KEY, DEV_FIX_CMD_KEY
from tests.support.binaries import requires_module
from tests.support.gitrepo import fresh_repo, git
from tests.support.tmpdirs import tracked_mkdtemp

IDENT = {f"GIT_{who}_{key}": value for who in ("AUTHOR", "COMMITTER") for key, value in (("NAME", "t"), ("EMAIL", "t@t"))}
RUFFBASE = f"{sys.executable} -I {TOOLS}/ruff_baseline.py --check --rules E501 --scan src"  # what `scripts/dev.sh ruffbase` runs, for the scratch repo


class EndCheckTest(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, IDENT)
        env.start()
        self.addCleanup(env.stop)
        self.d = tracked_mkdtemp()
        main = fresh_repo(f"{self.d}/main", "dev")
        Path(main, "src").mkdir()
        Path(main, "src", "a.py").write_text("x = 1\n", encoding="utf-8")
        git(main, "add", "-A")
        git(main, "commit", "-qm", "base")
        Path(self.d, ".work", "s").mkdir(parents=True)
        Path(self.d, ".work", "s", "task-1.md").write_text("Predicted paths: src/a.py\n", encoding="utf-8")
        self.main = main

    def start(self, cmd, fix=None):
        Path(self.d, "pipeline.local.json").write_text(
            json.dumps({"repo": "main", "branch_work": "dev", DEV_END_CHECK_CMD_KEY: cmd, DEV_FIX_CMD_KEY: fix}), encoding="utf-8"
        )
        self.job = Path(worktree.create(self.d, "s", "task-1")["root"])
        self.addCleanup(worktree_merge.remove, self.d, "s", "task-1", True)

    def commit(self, text):
        """The dev writes TEXT to src/a.py and commits. -> (exit code, stderr)."""
        (self.job / "src" / "a.py").write_text(text, encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            try:
                wt.main(["commit", "--stage", "s", "--task", "task-1", "--subject", "feat(a): change the value", "--dir", self.d])
            except SystemExit as e:
                return e.code, err.getvalue()
        return 0, err.getvalue()

    @requires_module("ruff")
    def test_an_over_long_line_of_the_change_comes_back_to_the_dev(self):
        self.start(RUFFBASE)
        code, err = self.commit(f'x = "{"y" * 400}"\n')
        self.assertEqual(code, wt.END_CHECK_RED)
        self.assertIn("E501", err)
        self.assertIn("src/a.py", err)
        self.assertEqual(git(str(self.job), "log", "-1", "--format=%s"), "feat(a): change the value")  # the work is kept
        self.assertEqual(self.commit("x = 2\n"), (0, ""))

    def test_the_check_runs_in_the_job_worktree(self):
        self.start("grep -q job src/a.py")
        self.assertEqual(self.commit("job = 1\n"), (0, ""))
        self.assertEqual(self.commit("main = 1\n")[0], wt.END_CHECK_RED)

    def test_no_setting_runs_nothing(self):
        self.start(None)
        self.assertEqual(self.commit("x = 3\n"), (0, ""))

    def test_the_autofix_runs_on_the_changed_files_before_the_commit_and_the_check(self):
        self.start("! grep -rq BAD src", fix="sed -i s/BAD/good/ {files}")
        (self.job / "src" / "new file.py").write_text("n = 'BAD'\n", encoding="utf-8")
        self.assertEqual(self.commit("x = 'BAD'\n"), (0, ""))
        self.assertEqual(git(str(self.job), "show", "HEAD:src/a.py"), "x = 'good'")
        self.assertEqual(git(str(self.job), "show", "HEAD:src/new file.py"), "n = 'good'")

    def test_the_autofix_gets_the_changed_files_only_and_a_red_one_stops_nothing(self):
        self.start(None, fix="echo {files} > ../seen; exit 1")
        (self.job / "src" / "b.py").write_text("y = 1\n", encoding="utf-8")
        self.assertEqual(self.commit("x = 4\n")[0], 0)
        self.assertEqual(self.commit("x = 5\n")[0], 0)
        self.assertEqual((self.job.parent / "seen").read_text(encoding="utf-8"), "src/a.py\n")

    def test_a_broken_fix_command_is_reported_and_the_commit_stays(self):
        self.start(None, fix="no-such-fixer {files}")
        code, err = self.commit("x = 6\n")
        self.assertEqual(code, 0)
        self.assertIn("the autofix `no-such-fixer {files}` exited red", err)
        self.assertIn("not found", err)
        self.assertEqual(git(str(self.job), "show", "HEAD:src/a.py"), "x = 6")

    def test_the_changed_files_of_a_nested_repo_are_fixed_in_the_same_run(self):
        nested = fresh_repo(f"{self.main}/inner", "dev")
        Path(nested, "n.py").write_text("n = 1\n", encoding="utf-8")
        git(nested, "add", "-A")
        git(nested, "commit", "-qm", "base")
        Path(self.d, ".work", "s", "task-1.md").write_text("Predicted paths: src/a.py, inner/n.py\n", encoding="utf-8")
        self.start(None, fix="echo run >> ../runs; sed -i s/BAD/good/ {files}")
        (self.job / "inner" / "n.py").write_text("n = 'BAD'\n", encoding="utf-8")
        self.assertEqual(self.commit("x = 'BAD'\n"), (0, ""))
        self.assertEqual(git(str(self.job / "inner"), "show", "HEAD:n.py"), "n = 'good'")
        self.assertEqual((self.job.parent / "runs").read_text(encoding="utf-8"), "run\n")


if __name__ == "__main__":
    unittest.main()
