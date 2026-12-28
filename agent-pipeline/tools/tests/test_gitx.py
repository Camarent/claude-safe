"""gitx: out raises on failure, try_out gives None, run gives the process; a timeout is named."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import gitx


class GitxTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        subprocess.run(["git", "init", "-q", self.d], check=True)

    def test_out_returns_stdout_without_trailing_newline(self):
        self.assertEqual(gitx.out(self.d, "rev-parse", "--is-inside-work-tree"), "true")

    def test_out_raises_on_failure(self):
        with self.assertRaisesRegex(RuntimeError, "rev-parse"):
            gitx.out(self.d, "rev-parse", "--verify", "nope")

    def test_out_without_check_returns_stdout(self):
        self.assertEqual(gitx.out(self.d, "rev-parse", "--verify", "nope", check=False), "")

    def test_try_out_none_on_failure(self):
        self.assertIsNone(gitx.try_out(self.d, "rev-parse", "--verify", "nope"))
        self.assertEqual(gitx.try_out(self.d, "rev-parse", "--is-inside-work-tree"), "true\n")

    def test_run_gives_the_process(self):
        self.assertNotEqual(gitx.run(self.d, "rev-parse", "--verify", "nope").returncode, 0)

    def test_run_input_reaches_stdin(self):
        with open(os.path.join(self.d, ".gitignore"), "w") as f:
            f.write("skip.txt\n")
        r = gitx.run(self.d, "check-ignore", "-z", "--stdin", stdin_text="skip.txt\0keep.txt\0")
        self.assertEqual(r.stdout, "skip.txt\0")

    def test_ignored_reports_only_ignored_untracked_paths(self):
        with open(os.path.join(self.d, ".gitignore"), "w") as f:
            f.write("skip.txt\nlog.txt\n")
        for name in ("skip.txt", "log.txt", "keep.txt"):
            with open(os.path.join(self.d, name), "w") as f:
                f.write("x\n")
        subprocess.run(["git", "-C", self.d, "add", "-f", "log.txt"], check=True)  # tracked despite the ignore rule
        outside = os.path.join(os.path.dirname(self.d), "outside-of-repo.txt")
        self.assertEqual(gitx.ignored(self.d, ["skip.txt", "log.txt", "keep.txt", outside]), ["skip.txt"])

    def _head_reflog_of_a_commit(self, env):
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
        with unittest.mock.patch.dict(os.environ, env, clear=True):
            gitx.out(self.d, *identity, "commit", "-q", "--allow-empty", "-m", "one")
        return gitx.out(self.d, "log", "-g", "-1", "--format=%gs", "HEAD")

    def test_commit_marks_the_head_reflog_as_pipeline(self):
        env = {k: v for k, v in os.environ.items() if k not in ("GIT_REFLOG_ACTION", "ORCH_IN_PTEST")}
        self.assertEqual(self._head_reflog_of_a_commit(env), "pipeline: one")

    def test_commit_keeps_a_reflog_action_already_set(self):
        env = {k: v for k, v in os.environ.items() if k != "ORCH_IN_PTEST"}
        self.assertEqual(self._head_reflog_of_a_commit({**env, "GIT_REFLOG_ACTION": "outer"}), "outer: one")

    def test_commit_inside_a_test_run_is_not_marked(self):
        env = {k: v for k, v in os.environ.items() if k != "GIT_REFLOG_ACTION"}
        self.assertEqual(self._head_reflog_of_a_commit({**env, "ORCH_IN_PTEST": "1"}), "commit (initial): one")

    def test_timeout_is_named(self):
        hung = unittest.mock.patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired(["git"], 5))
        with hung, self.assertRaisesRegex(RuntimeError, "timed out after 5 s"):
            gitx.out(self.d, "merge", "x")


LOCKED = subprocess.CompletedProcess(["git"], 128, "", "fatal: Unable to create '/r/.git/index.lock': File exists.\n")
INDEX_LOCKED = subprocess.CompletedProcess(["git"], 128, "", "fatal: cannot lock ref: index.lock exists\n")
OK = subprocess.CompletedProcess(["git"], 0, "", "")
OTHER_FAIL = subprocess.CompletedProcess(["git"], 1, "nothing to commit\n", "")


class RunLockedTest(unittest.TestCase):
    def _call(self, results, *args):
        """run_locked with a fake runner that yields RESULTS in order, and a fake sleep: -> (result, runner calls, pauses)."""
        seq, calls = iter(results), []
        pauses: list[float] = []

        def runner(repo, *a, timeout=None):
            calls.append(a)
            return next(seq)

        r = gitx.run_locked("/r", *args, runner=runner, sleep=pauses.append)
        return r, calls, pauses

    def test_commit_retried_on_index_lock_then_succeeds(self):
        r, calls, pauses = self._call([INDEX_LOCKED, INDEX_LOCKED, OK], "commit", "-m", "x")
        self.assertIs(r, OK)
        self.assertEqual(len(calls), 3)
        self.assertEqual(pauses, [gitx.GIT_LOCK_RETRY_S] * 2)

    def test_worktree_add_retried_on_unable_to_create(self):
        r, calls, pauses = self._call([LOCKED, OK], "worktree", "add", "p", "b")
        self.assertIs(r, OK)
        self.assertEqual(len(calls), 2)
        self.assertEqual(pauses, [gitx.GIT_LOCK_RETRY_S])

    def test_last_lock_failure_returned_unchanged_after_limit(self):
        last = subprocess.CompletedProcess(["git"], 128, "", "fatal: Unable to create 'x.lock'\n")
        results = [LOCKED] * gitx.GIT_LOCK_RETRY_MAX + [last]
        r, calls, pauses = self._call(results, "commit", "-m", "x")
        self.assertIs(r, last)
        self.assertEqual(len(calls), gitx.GIT_LOCK_RETRY_MAX + 1)
        self.assertEqual(len(pauses), gitx.GIT_LOCK_RETRY_MAX)

    def test_other_commit_failure_not_retried(self):
        r, calls, pauses = self._call([OTHER_FAIL, OK], "commit", "-m", "x")
        self.assertIs(r, OTHER_FAIL)
        self.assertEqual(len(calls), 1)
        self.assertEqual(pauses, [])

    def test_other_subcommand_not_retried_even_on_lock(self):
        r, calls, pauses = self._call([INDEX_LOCKED, OK], "status", "--porcelain")
        self.assertIs(r, INDEX_LOCKED)
        self.assertEqual(len(calls), 1)
        self.assertEqual(pauses, [])

    def test_first_try_success_no_pause(self):
        r, calls, pauses = self._call([OK], "commit", "-m", "x")
        self.assertIs(r, OK)
        self.assertEqual((len(calls), pauses), (1, []))

    def test_is_lock_failure_needs_failure_and_marker(self):
        self.assertFalse(gitx.is_lock_failure(OK))
        self.assertFalse(gitx.is_lock_failure(OTHER_FAIL))
        self.assertTrue(gitx.is_lock_failure(LOCKED))
        self.assertTrue(gitx.is_lock_failure(INDEX_LOCKED))


if __name__ == "__main__":
    unittest.main()
