"""Session cwd and write-guard env per agent kind: dev runs in its job worktree, the other roles keep the project dir."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import driver, feature_review, plan_review
from pipeline.configuration import (
    ADD_DIR_FLAG,
    ENV_GUARD_ALLOW,
    ENV_GUARD_JOB,
    ENV_GUARD_LOG,
    ENV_GUARD_MAIN,
    ENV_GUARD_WORKTREE,
    ENV_OUTPUT_FILES,
    ENV_PLAN_FOLDER,
    GUARD_LOG_FILE,
    REPORTS_DIR,
    SCRATCH_ADD_DIR,
    SCRATCH_DIR,
    WORK_DIR,
)


class TestSessionCwd(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        with open(os.path.join(self.root, "pipeline.local.json"), "w") as f:  # worktree mode on for the project dir, which is no git repo
            f.write('{"worktrees": true}')
        self.wt = os.path.join(self.root, "wt-task-1")
        self.c = SimpleNamespace(
            a=SimpleNamespace(stage="s", dir=self.root),
            stage="s",
            feature="s",
            dir=self.root,
            w=os.path.join(self.root, WORK_DIR, "s"),
            log=os.path.join(self.root, WORK_DIR, "s", "orch.jsonl"),
        )
        self.dev = {"id": "d1", "agent": "dev", "model": "", "prompt": "p", "task": "task-1"}

    def _job(self, root):
        """Patch job_info: a job worktree at `root`, or none when root is None."""
        info = None if root is None else {"root": root}
        return mock.patch.object(driver, "job_info", return_value=info)

    def test_dev_gets_worktree(self):
        with self._job(self.wt):
            self.assertEqual(driver.session_cwd(self.c, self.dev), self.wt)

    def test_other_agents_keep_dir(self):
        with self._job(self.wt):
            for agent in ("reviewer", "architect", "scout", "sec-auditor"):
                d = dict(self.dev, agent=agent)
                self.assertEqual(driver.session_cwd(self.c, d), self.root, agent)

    def test_no_worktree_mode_keeps_dir(self):
        with self._job(None):
            self.assertEqual(driver.session_cwd(self.c, self.dev), self.root)
            self.assertEqual(driver.guard_env(self.c, self.dev), {})

    def test_only_an_architect_session_is_told_its_plan_folder(self):
        seen: list = []

        def session(*_args, env_extra, **_options):
            seen.append(env_extra.get(ENV_PLAN_FOLDER))
            return {}

        sessions = mock.patch.object(driver.session_mod, "session_of", return_value=session)
        with self._job(None), sessions, mock.patch.object(driver, "route_of", return_value=(None, None)):
            for agent in ("architect", "plan-reviewer", "docs-writer"):
                driver._dev_session(self.c, dict(self.dev, agent=agent), "report", [])
        self.assertEqual(seen, [self.c.w, None, None])

        def rounds(_kind, _dispatch, fix, *_args, **_options):
            fix("note")
            raise InterruptedError  # what the review does with the answer is not the matter here

        plan = feature_review.PhasePlan("s", self.c.w, "p", 1)
        with sessions, mock.patch.object(plan_review, "run_review", side_effect=rounds), self.assertRaises(InterruptedError):
            feature_review.review(self.c, plan, plan_review.KIND_TASK)
        self.assertEqual(seen[3:], [self.c.w])

    def test_guard_env_binds_dev_to_worktree(self):
        with self._job(self.wt):
            env = driver.guard_env(self.c, self.dev)
        self.assertEqual(env[ENV_GUARD_WORKTREE], self.wt)
        self.assertEqual(env[ENV_GUARD_MAIN], os.path.abspath(self.root))
        self.assertEqual(env[ENV_GUARD_JOB], self.dev["task"])
        self.assertEqual(env[ENV_GUARD_LOG], os.path.join(self.c.w, GUARD_LOG_FILE))
        self.assertEqual(
            env[ENV_GUARD_ALLOW].split(os.pathsep),
            [os.path.join(self.c.w, REPORTS_DIR), os.path.join(self.c.w, SCRATCH_DIR)],
        )

    def _run_popen(self, d):
        """run_one of dispatch D with a fake Popen; -> (argv, kwargs) of the claude call."""
        calls = []
        real_popen = subprocess.Popen

        def fake_popen(argv, **kw):  # the claude call is faked; git calls of project() run for real
            if argv[0] != "claude":
                return real_popen(argv, **kw)
            calls.append((argv, kw))
            return SimpleNamespace(pid=1, returncode=0, communicate=lambda timeout=None: ('{"result": "ok", "is_error": false}', ""))

        with (
            mock.patch.object(driver.claude.subprocess, "Popen", side_effect=fake_popen),
            mock.patch.object(driver, "orch", return_value={}),
            mock.patch.object(driver, "review_begin", return_value=""),
            mock.patch.object(driver, "review_reset", return_value=""),
            mock.patch.object(driver, "review_root", return_value=self.wt),
            mock.patch.object(driver, "dispatch_task", return_value="task-1"),
            self._job(self.wt),
        ):
            driver.run_one(self.c, d)
        self.assertEqual(len(calls), 1)
        return calls[0]

    def test_popen_cwd_per_agent(self):
        cases = {"dev": self.wt, "reviewer": self.root, "architect": self.root, "scout": self.root}
        for agent, cwd in cases.items():
            with self.subTest(agent=agent):
                _, kw = self._run_popen(dict(self.dev, agent=agent))
                self.assertEqual(kw["cwd"], cwd)

    def test_dev_argv_adds_work_and_scratch_dirs(self):
        argv, _ = self._run_popen(self.dev)
        pairs = [(argv[i], argv[i + 1]) for i in range(len(argv) - 1) if argv[i] == ADD_DIR_FLAG]
        self.assertIn((ADD_DIR_FLAG, os.path.join(self.root, WORK_DIR)), pairs)
        self.assertIn((ADD_DIR_FLAG, SCRATCH_ADD_DIR), pairs)

    def _task_file(self, text):
        """Write the task file of the dev dispatch (task-1.md in the stage folder) with TEXT."""
        os.makedirs(self.c.w, exist_ok=True)
        with open(os.path.join(self.c.w, "task-1.md"), "w", encoding="utf-8") as f:
            f.write(text)

    def test_output_env_keeps_only_work_folder_outputs(self):
        self._task_file("Type: report\nOutputs: .work/s/notes.md, .work/s/../../escape.md, .work/s/../t/x.md, /etc/hosts, docs/a.md\n")
        env = driver.output_env(self.c, self.dev)
        self.assertEqual(env, {ENV_OUTPUT_FILES: os.path.join(self.root, WORK_DIR, "s", "notes.md")})

    def test_output_env_resolves_a_symlinked_work_folder(self):
        self._task_file("Type: report\nOutputs: .work/s/notes.md\n")
        elsewhere = tempfile.TemporaryDirectory()
        self.addCleanup(elsewhere.cleanup)
        work = os.path.join(self.root, WORK_DIR)
        target = os.path.join(os.path.realpath(elsewhere.name), WORK_DIR)
        os.rename(work, target)
        os.symlink(target, work)
        env = driver.output_env(self.c, self.dev)
        self.assertEqual(env, {ENV_OUTPUT_FILES: os.path.join(target, "s", "notes.md")})

    def test_output_env_empty_without_an_outputs_line(self):
        self._task_file("Type: report\nPredicted paths: docs/a.md\n")
        self.assertEqual(driver.output_env(self.c, self.dev), {})

    def test_output_env_empty_for_a_code_task(self):
        self._task_file("Type: code\nOutputs: .work/s/notes.md\n")
        self.assertEqual(driver.output_env(self.c, self.dev), {})

    def test_dev_popen_env_carries_the_output_files(self):
        self._task_file("Type: report\nOutputs: .work/s/notes.md\n")
        _, kw = self._run_popen(self.dev)
        self.assertEqual(kw["env"][ENV_OUTPUT_FILES], os.path.join(self.root, WORK_DIR, "s", "notes.md"))

    def test_dev_env_has_guard(self):
        _, kw = self._run_popen(self.dev)
        self.assertEqual(kw["env"][ENV_GUARD_WORKTREE], self.wt)
        self.assertEqual(kw["env"][ENV_GUARD_JOB], self.dev["task"])


if __name__ == "__main__":
    unittest.main()
