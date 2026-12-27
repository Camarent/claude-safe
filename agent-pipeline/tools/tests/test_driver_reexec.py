"""pipeline.driver_reexec: a real git repo with two commits drives request_reexec and reexec_now. A commit under the tools dir is noted once with the HEAD sha as marker and re-execs once after; a decoy commit outside it is not noted; a symlinked repo path still matches the tools dir. _ask starts nothing while a re-exec is pending."""

import os
import subprocess
import sys
import tempfile
import types
import unittest
from concurrent.futures import Future
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_wave, driver, driver_reexec
from pipeline.configuration import ORCH_LOG, REEXEC_ENV

GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]


def git(repo, *args):
    """Run git in REPO, fail the test on error, return stdout."""
    r = subprocess.run(["git", "-C", repo, *GIT_ID, *args], capture_output=True, text=True, check=True)
    return r.stdout.strip()


def write(repo, rel, text):
    """Create or overwrite REL under REPO with TEXT, making parent dirs."""
    full = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as f:
        f.write(text)


class ReexecRealGit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.repo = os.path.join(self.tmp, "repo")
        self.tools = os.path.join(self.repo, "tools")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q")
        write(self.repo, "tools/a.py", "A = 1\n")
        write(self.repo, "other/x.txt", "x\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "first")
        patcher = mock.patch.object(driver_reexec, "TOOLS_DIR", self.tools)
        patcher.start()
        self.addCleanup(patcher.stop)
        driver_reexec.PENDING.clear()
        self.addCleanup(driver_reexec.PENDING.clear)
        self.calls = []

    def fake_exec(self, argv, environ):
        self.calls.append((list(argv), dict(environ)))

    def commit(self, rel, text, msg):
        write(self.repo, rel, text)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", msg)

    def request(self, repo, env):
        return driver_reexec.request_reexec(repo, environ=env)

    def reexec(self, env):
        return driver_reexec.reexec_now(environ=env, execute=self.fake_exec, argv=["driver.py"])

    def test_tools_commit_is_pending_until_reexec_now(self):
        self.commit("tools/b.py", "B = 2\n", "touch tools")
        env: dict[str, str] = {}
        self.assertTrue(self.request(self.repo, env))
        self.assertTrue(driver_reexec.reexec_pending())
        self.assertEqual(self.calls, [])  # C1: noting the change replaces nothing
        self.assertNotIn(REEXEC_ENV, env)

    def test_reexec_now_runs_once_with_head_marker(self):
        self.commit("tools/b.py", "B = 2\n", "touch tools")
        head = git(self.repo, "rev-parse", "HEAD")
        env: dict[str, str] = {}
        self.request(self.repo, env)
        self.assertTrue(self.reexec(env))
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(env[REEXEC_ENV], head)
        self.assertEqual(self.calls[0][0], ["driver.py"])
        self.assertFalse(driver_reexec.reexec_pending())
        self.assertFalse(self.reexec(env))  # nothing pending: no second exec
        self.assertEqual(len(self.calls), 1)

    def test_decoy_commit_outside_tools_is_not_pending(self):
        self.commit("other/x.txt", "y\n", "touch other")
        env: dict[str, str] = {}
        self.assertFalse(self.request(self.repo, env))
        self.assertFalse(self.reexec(env))
        self.assertEqual(self.calls, [])
        self.assertNotIn(REEXEC_ENV, env)

    def test_tools_in_other_repo_is_not_pending(self):
        other_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(other_tmp.cleanup)
        other = os.path.join(other_tmp.name, "other-project")
        os.makedirs(other)
        git(other, "init", "-q")
        write(other, "tools/a.py", "A = 1\n")
        git(other, "add", "-A")
        git(other, "commit", "-q", "-m", "first in other project")
        write(other, "tools/b.py", "B = 2\n")
        git(other, "add", "-A")
        git(other, "commit", "-q", "-m", "tools-named file in other project")
        env: dict[str, str] = {}
        self.assertFalse(self.request(other, env))
        self.assertFalse(self.reexec(env))
        self.assertEqual(self.calls, [])
        self.assertNotIn(REEXEC_ENV, env)

    def test_marker_with_same_sha_is_not_requested(self):
        self.commit("tools/b.py", "B = 2\n", "touch tools")
        head = git(self.repo, "rev-parse", "HEAD")
        env = {REEXEC_ENV: head}  # C3: a restarted driver with this sha does not re-exec again
        self.assertFalse(self.request(self.repo, env))
        self.assertFalse(driver_reexec.reexec_pending())

    def test_symlinked_repo_path_still_matches_tools_dir(self):
        self.commit("tools/b.py", "B = 2\n", "touch tools")
        head = git(self.repo, "rev-parse", "HEAD")
        link = os.path.join(self.tmp, "link")
        os.symlink(self.repo, link)
        env: dict[str, str] = {}
        self.assertTrue(self.request(link, env))
        self.assertTrue(self.reexec(env))
        self.assertEqual(env[REEXEC_ENV], head)

    def test_symlink_under_tools_pointing_outside_still_reexecs(self):
        os.symlink("../other/x.txt", os.path.join(self.repo, "tools", "link.py"))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "tools symlink to outside")
        head = git(self.repo, "rev-parse", "HEAD")
        env: dict[str, str] = {}
        self.assertTrue(self.request(self.repo, env))
        self.assertTrue(self.reexec(env))
        self.assertEqual(env[REEXEC_ENV], head)


class AskWhilePending(unittest.TestCase):
    """_ask with fakes: nothing new starts while a re-exec is pending (C2)."""

    def setUp(self):
        driver_reexec.PENDING.clear()
        self.addCleanup(driver_reexec.PENDING.clear)
        self.a = types.SimpleNamespace(stage="s", dir="d")
        self.orch = mock.patch.object(driver, "orch_inproc", return_value={"action": "dispatch", "dispatches": []})
        self.mock_orch = self.orch.start()
        self.addCleanup(self.orch.stop)

    def test_pending_before_ask_starts_nothing(self):
        driver_reexec.PENDING["sha"] = "sha-new"
        self.assertEqual(cli_wave._ask(self.a, None), {"action": "reexec"})
        self.mock_orch.assert_not_called()

    def test_decision_that_merged_tools_starts_nothing(self):
        def merge_then_dispatch(cmd, stage, run_dir, *extra):
            driver_reexec.PENDING["sha"] = "sha-new"  # the decision ran refresh_index
            return {"action": "dispatch", "dispatches": [{"id": "t1"}]}

        self.mock_orch.side_effect = merge_then_dispatch
        self.assertEqual(cli_wave._ask(self.a, None), {"action": "reexec"})


class _FakePool:
    """A pool whose steps finish only when the test sets their future (C1: the loop waits for them)."""

    def __init__(self):
        self.futures: list[Future] = []

    def submit(self, _fn, *_args):
        f: Future = Future()
        self.futures.append(f)
        return f


class RunLoopReexecWaits(unittest.TestCase):
    """The real cli_wave.run_loop and driver.run_slots, with a fake pool and wait: a tools change noted while a step runs
    starts nothing new and does not replace the process; the re-exec runs once, after the running step is recorded (C1)."""

    def setUp(self):
        driver_reexec.PENDING.clear()
        self.addCleanup(driver_reexec.PENDING.clear)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.w = os.path.join(tmp.name, "stg")
        os.makedirs(self.w)
        self.tools = os.path.realpath(os.path.join(tmp.name, "tools"))
        patcher = mock.patch.object(driver_reexec, "TOOLS_DIR", self.tools)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_tools_change_during_a_step_waits_for_it_then_reexecs_once(self):
        step = {"id": "a1", "agent": "script", "model": None, "prompt": ""}
        orch = mock.patch.object(
            driver, "orch_inproc", side_effect=[{"action": "dispatch", "dispatches": [step]}]
        )  # a second decision would raise: nothing new may start while the tools change is pending
        orch.start()
        self.addCleanup(orch.stop)
        pool = _FakePool()
        real_run_slots = driver.run_slots
        waits: list[int] = []  # reexec_now calls seen at each wait: none while the step runs
        finished: list[bool] = []  # all steps done when the re-exec ran

        def fake_wait(fs, return_when):
            waits.append(rx.call_count)
            if len(waits) == 1:  # the step is in flight: a merge of the tools is noted
                driver_reexec.request_reexec("/repo", changed=lambda _r: ("sha-new", [os.path.join(self.tools, "pipeline", "x.py")]), environ={})
                return set(), set(fs)
            (f,) = fs
            f.set_result((step, {"result": ""}, {}))
            return {f}, set()

        def run_slots(c, ask, admit):
            return real_run_slots(c, ask=ask, admit=admit, pool=pool, wait=fake_wait, clock=lambda: 0.0)

        a = types.SimpleNamespace(stage="stg", dir=self.w, max_dispatches=None, max_budget_usd=None)
        c = types.SimpleNamespace(
            w=self.w,
            dir=self.w,
            stage="stg",
            log=os.path.join(self.w, ORCH_LOG),
            metrics=os.path.join(self.w, "metrics.jsonl"),
            cost=0.0,
            wave=0,
            disp=0,
            sessions=0,
            tasks=lambda: {},
        )
        with (
            mock.patch.object(driver, "run_slots", side_effect=run_slots),
            mock.patch.object(driver_reexec, "reexec_now", side_effect=lambda **_k: finished.append(all(f.done() for f in pool.futures))) as rx,
            mock.patch.object(cli_wave, "_limit_hit", return_value=None),
            mock.patch.object(cli_wave, "order_by_model", side_effect=lambda ds: ds),
            mock.patch.object(cli_wave.progress, "status_line", return_value=""),
            mock.patch.object(cli_wave, "_LiveEvents"),
            mock.patch.object(driver.metrics, "session_line"),
            mock.patch.object(driver.metrics, "wave_line"),
            mock.patch.object(cli_wave.metrics, "total_line"),
        ):
            rc = cli_wave.run_loop(a, c)
        self.assertEqual(rc, 0)
        self.assertEqual(waits, [0, 0])  # a re-exec was never called while the step was in flight
        self.assertEqual(rx.call_count, 1)  # then exactly once, after the step was recorded
        self.assertEqual(finished, [True])


if __name__ == "__main__":
    unittest.main()
