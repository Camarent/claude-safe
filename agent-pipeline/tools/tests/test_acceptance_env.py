"""Acceptance checks run in the gate environment: the acceptance worktree is the test_env root, and `cs-qrun --postgres --` lines keep the flag."""

import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import qrun
from pipeline import acceptance
from pipeline.configuration import ENV_ACCEPT_ROOT, ENV_SCRIPT_TIMEOUT, QRUN_PG_FLAG
from tests.support.tmpdirs import tracked_mkdtemp

TEST_ENV_VAR = "ACCEPT_ENV_LIB_ROOT"


class FakeRun:
    """Stands in for subprocess.run: records argv, cwd and env of each call, returns a green result."""

    def __init__(self):
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        return mock.Mock(returncode=0, stdout="", stderr="")


class QrunRunnerEnvTest(unittest.TestCase):
    def run_check(self, cmd):
        fake = FakeRun()
        with mock.patch.object(acceptance.subprocess, "run", fake):
            acceptance.qrun_runner(cmd, "/acc/worktree", 30)
        self.assertEqual(len(fake.calls), 1)
        return fake.calls[0]

    def test_check_env_names_the_acceptance_worktree(self):
        _argv, kwargs = self.run_check("cs-qrun -- pytest")
        self.assertEqual(kwargs["cwd"], "/acc/worktree")
        self.assertEqual(kwargs["env"][ENV_ACCEPT_ROOT], "/acc/worktree")
        self.assertEqual(kwargs["env"][ENV_SCRIPT_TIMEOUT], "30")

    def test_plain_check_has_no_postgres_flag(self):
        argv, _kwargs = self.run_check("cs-qrun -- pytest -q")
        self.assertNotIn(QRUN_PG_FLAG, argv)
        self.assertEqual(argv[-3:], ["sh", "-c", "pytest -q"])

    def test_postgres_prefix_passes_the_flag_to_qrun(self):
        argv, _kwargs = self.run_check("cs-qrun --postgres -- pytest -q")
        self.assertEqual(argv[-4:], ["--", "sh", "-c", "pytest -q"])
        self.assertIn(QRUN_PG_FLAG, argv)
        self.assertLess(argv.index(QRUN_PG_FLAG), argv.index("--"))


class TestEnvAcceptanceRootTest(unittest.TestCase):
    def test_acceptance_worktree_is_the_test_env_root(self):
        t = os.path.realpath(tracked_mkdtemp())
        json.dump({"repo": "kit", "test_env": {TEST_ENV_VAR: "./lib"}}, open(f"{t}/pipeline.json", "w"))
        os.makedirs(f"{t}/kit")
        acc = f"{t}/acc-tmp"
        os.makedirs(acc)
        old = os.getcwd()
        try:
            os.chdir(acc)
            with mock.patch.dict(os.environ, {ENV_ACCEPT_ROOT: acc}):
                self.assertEqual(qrun._test_env()[TEST_ENV_VAR], f"{acc}/lib")
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop(ENV_ACCEPT_ROOT, None)
                self.assertEqual(qrun._test_env()[TEST_ENV_VAR], f"{t}/kit/lib")
        finally:
            os.chdir(old)


if __name__ == "__main__":
    unittest.main()
