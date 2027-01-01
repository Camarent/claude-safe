import json
import os
import sys
import unittest
import unittest.mock
from typing import Any, cast

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import qrun
from tests.support.tmpdirs import tracked_mkdtemp


class TestEnvRoot(unittest.TestCase):
    def test_worktree_is_root(self):
        t = os.path.realpath(tracked_mkdtemp())
        json.dump({"test_env": {"SAMPLE_LIB_ROOT": "."}}, open(f"{t}/pipeline.json", "w"))
        wt = f"{t}/.wt/s/task-alpha/kit/sub"
        os.makedirs(wt)
        os.makedirs(f"{t}/src")
        old, saved = os.getcwd(), os.environ.pop("SAMPLE_LIB_ROOT", None)
        try:
            os.chdir(f"{t}/src")
            self.assertEqual(qrun._test_env()["SAMPLE_LIB_ROOT"], t)
            os.chdir(wt)
            self.assertEqual(qrun._test_env()["SAMPLE_LIB_ROOT"], f"{t}/.wt/s/task-alpha/kit")
        finally:
            os.chdir(old)
            if saved is not None:
                os.environ["SAMPLE_LIB_ROOT"] = saved

    def test_nested_phase_stage_root_is_the_job_worktree(self):
        t = os.path.join(os.path.realpath(tracked_mkdtemp()), "repo")
        os.makedirs(t)
        json.dump({"test_env": {"SAMPLE_LIB_ROOT": "."}}, open(f"{t}/pipeline.json", "w"))
        wt = f"{t}/.wt/f/phases/01-x/task-1/repo/sub"
        os.makedirs(wt)
        old, saved = os.getcwd(), os.environ.pop("SAMPLE_LIB_ROOT", None)
        try:
            os.chdir(wt)
            self.assertEqual(qrun._test_env()["SAMPLE_LIB_ROOT"], f"{t}/.wt/f/phases/01-x/task-1/repo")
        finally:
            os.chdir(old)
            if saved is not None:
                os.environ["SAMPLE_LIB_ROOT"] = saved

    def test_repo_named_only_outside_pipeline_json_roots_at_the_job_worktree(self):
        # no `repo` in pipeline.json (set only in an override or pipeline.local.json): no part matches the basename of the checkout
        t = os.path.realpath(tracked_mkdtemp())
        json.dump({"test_env": {"SAMPLE_LIB_ROOT": "."}}, open(f"{t}/pipeline.json", "w"))
        wt = f"{t}/.wt/s/task-alpha/kit/sub"
        os.makedirs(wt)
        old, saved = os.getcwd(), os.environ.pop("SAMPLE_LIB_ROOT", None)
        try:
            os.chdir(wt)
            self.assertEqual(qrun._test_env()["SAMPLE_LIB_ROOT"], f"{t}/.wt/s/task-alpha/kit")
        finally:
            os.chdir(old)
            if saved is not None:
                os.environ["SAMPLE_LIB_ROOT"] = saved

    def test_nested_stage_without_repo_key_roots_at_the_git_holding_job_worktree(self):
        # the job worktree folder `kit` differs from the workspace folder `ws`; the nested stage `f/phases/01-x` holds slashes
        t = os.path.join(os.path.realpath(tracked_mkdtemp()), "ws")
        os.makedirs(t)
        json.dump({"test_env": {"SAMPLE_LIB_ROOT": "."}}, open(f"{t}/pipeline.json", "w"))
        job = f"{t}/.wt/f/phases/01-x/task-1/kit"
        os.makedirs(f"{job}/sub")
        open(f"{job}/.git", "w").close()  # a job worktree holds a `.git` file
        old, saved = os.getcwd(), os.environ.pop("SAMPLE_LIB_ROOT", None)
        try:
            os.chdir(f"{job}/sub")
            self.assertEqual(qrun._test_env()["SAMPLE_LIB_ROOT"], job)
        finally:
            os.chdir(old)
            if saved is not None:
                os.environ["SAMPLE_LIB_ROOT"] = saved


class TestBytecodeEnv(unittest.TestCase):
    def run_echo(self):
        log = os.path.join(tracked_mkdtemp(), "q.log")
        lines, rc = qrun._run(["sh", "-c", 'printf %s "$PYTHONDONTWRITEBYTECODE"'], log)
        self.assertEqual(rc, 0)
        return lines[0] if lines else ""

    def test_commands_get_dont_write_bytecode_and_test_env_may_override(self):
        self.assertEqual(self.run_echo(), "1")
        with unittest.mock.patch.object(qrun, "_test_env", return_value={"PYTHONDONTWRITEBYTECODE": "0"}):
            self.assertEqual(self.run_echo(), "0")


class TestSubreaper(unittest.TestCase):
    def test_missing_ctypes_is_ignored(self):  # review4 L1
        saved = sys.modules.get("ctypes")
        sys.modules["ctypes"] = cast(Any, None)  # a None entry makes `import ctypes` raise ImportError
        try:
            self.assertIsNone(qrun._become_subreaper())  # ImportError is suppressed: no raise, no return value
        finally:
            if saved is not None:
                sys.modules["ctypes"] = saved
            else:
                del sys.modules["ctypes"]
        self.assertIs(sys.modules.get("ctypes"), saved)  # sys.modules restored


if __name__ == "__main__":
    unittest.main()
