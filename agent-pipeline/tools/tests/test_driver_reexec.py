"""pipeline.driver_reexec: a real git repo with two commits drives request_reexec and reexec_now. A commit under the tools dir is noted once with the HEAD sha as marker and re-execs once after; a decoy commit outside it is not noted; a symlinked repo path still matches the tools dir. _ask starts nothing while a re-exec is pending."""

import contextlib
import io
import os
import runpy
import subprocess
import sys
import tempfile
import types
import unittest
from concurrent.futures import Future
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_feature, cli_wave, cli_wave_lock, driver, driver_reexec
from pipeline.configuration import EV_DISPATCH, EV_RETRY, EXIT_BLOCKED, ORCH_LOG, REEXEC_ENV, SCRIPT, TASKS_FILE, TOOLS_DIR, WORK_DIR
from pipeline.run import Run
from pipeline.util import append_event, read_jsonl, unreported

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

    def test_dispatches_dropped_by_reexec_do_not_use_the_stale_rerun_budget(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.a = types.SimpleNamespace(stage="s", dir=tmp.name)
        write(tmp.name, os.path.join(WORK_DIR, "s", TASKS_FILE), "")
        log = os.path.join(tmp.name, WORK_DIR, "s", ORCH_LOG)

        def merge_then_dispatch(cmd, stage, run_dir, *extra):
            append_event(log, {"ev": EV_DISPATCH, "id": "a1", "task": "task-1", "role": SCRIPT})
            driver_reexec.PENDING["sha"] = "sha-new"
            return {"action": "dispatch", "dispatches": [{"id": "a1"}]}

        self.mock_orch.side_effect = merge_then_dispatch
        self.assertEqual(cli_wave._ask(self.a, None), {"action": "reexec"})
        evs = read_jsonl(log)
        self.assertEqual(unreported(evs), [])
        self.assertEqual((evs[-1]["ev"], evs[-1]["id"], evs[-1]["from"]), (EV_RETRY, "a1", "script"))
        self.assertNotIn("stale", evs[-1])


class FingerprintContent(unittest.TestCase):
    """The fingerprint follows the bytes, not the stat data. TOOLS_DIR is a temp dir."""

    def test_same_size_rewrite_with_same_mtime_changes_fingerprint(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(driver_reexec, "TOOLS_DIR", root):
            path = os.path.join(root, "tool.py")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("a = 1\n")
            st = os.stat(path)
            before = driver_reexec.tools_fingerprint()
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("a = 2\n")
            os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
            self.assertNotEqual(driver_reexec.tools_fingerprint(), before)


class TreeChangeSinceStart(unittest.TestCase):
    """_ask compares the tools fingerprint with the run's baseline before `orch next` (C1); an unchanged tree never re-execs (C3).
    The fingerprint is faked: no real tools dir is read or replaced."""

    def setUp(self):
        driver_reexec.PENDING.clear()
        self.addCleanup(driver_reexec.PENDING.clear)
        self.a = types.SimpleNamespace(stage="s", dir="d")
        orch = mock.patch.object(driver, "orch_inproc", return_value={"action": "dispatch", "dispatches": [{"id": "t1"}]})
        self.mock_orch = orch.start()
        self.addCleanup(orch.stop)
        self.current = "fp-new"
        fingerprint = mock.patch.object(driver_reexec, "tools_fingerprint", side_effect=lambda: self.current)
        fingerprint.start()
        self.addCleanup(fingerprint.stop)

    def test_tools_changed_since_baseline_starts_nothing_and_notes_reexec(self):
        self.assertEqual(cli_wave._ask(self.a, None, None, None, "fp-old"), {"action": "reexec"})
        self.mock_orch.assert_not_called()
        self.assertTrue(driver_reexec.reexec_pending())

    def test_unchanged_tools_dispatch_as_before(self):
        self.assertEqual(cli_wave._ask(self.a, None, None, None, "fp-new")["action"], "dispatch")
        self.mock_orch.assert_called_once()
        self.assertFalse(driver_reexec.reexec_pending())

    def test_no_baseline_means_no_check(self):
        self.assertEqual(cli_wave._ask(self.a, None)["action"], "dispatch")
        self.assertFalse(driver_reexec.reexec_pending())

    def test_restarted_driver_records_new_baseline_and_does_not_loop(self):
        cli_wave._ask(self.a, None, None, None, "fp-old")  # the change is noted
        env: dict[str, str] = {}
        execs: list[dict[str, str]] = []
        self.assertTrue(driver_reexec.reexec_now(environ=env, execute=lambda argv, e: execs.append(dict(e))))
        self.assertEqual(len(execs), 1)  # the fake execute ran once, with the marker set
        self.assertEqual(execs[0][REEXEC_ENV], "fp-new")
        self.assertFalse(driver_reexec.reexec_pending())
        # the restarted run records the current fingerprint as its baseline: it dispatches, no second re-exec
        self.assertEqual(cli_wave._ask(self.a, None, None, None, self.current)["action"], "dispatch")
        self.assertFalse(driver_reexec.tools_changed_since(self.current))
        self.assertFalse(driver_reexec.reexec_pending())

    def test_tools_fingerprint_vanished_file_is_retried_not_raised(self):
        def vanished():
            raise FileNotFoundError("tools file removed by a sync")

        with mock.patch.object(driver_reexec, "tools_fingerprint", side_effect=vanished):
            self.assertFalse(driver_reexec.tools_changed_since("fp-old"))
        self.assertFalse(driver_reexec.reexec_pending())


class OnClosingHook(unittest.TestCase):
    """_ask calls the closing hook for a closing dispatch only; a raising hook is logged and the dispatch goes on (C2)."""

    def setUp(self):
        driver_reexec.PENDING.clear()
        self.addCleanup(driver_reexec.PENDING.clear)
        self.a = types.SimpleNamespace(stage="s", dir="d")
        self.decision: dict = {"action": "dispatch", "dispatches": [{"id": "t1"}]}
        self.orch = mock.patch.object(driver, "orch_inproc", return_value=self.decision)
        self.orch.start()
        self.addCleanup(self.orch.stop)

    def test_closing_decision_calls_hook_with_run_and_ctx(self):
        self.decision["closing"] = True
        hook = mock.Mock()
        result = cli_wave._ask(self.a, "ctx", None, hook)
        hook.assert_called_once_with(self.a, "ctx")
        self.assertEqual(result["dispatches"], [{"id": "t1"}])

    def test_task_decision_does_not_call_hook(self):
        hook = mock.Mock()
        cli_wave._ask(self.a, "ctx", None, hook)
        hook.assert_not_called()

    def test_no_hook_closing_decision_is_unchanged(self):
        self.decision["closing"] = True
        self.assertEqual(cli_wave._ask(self.a, "ctx")["dispatches"], [{"id": "t1"}])

    def test_raising_hook_is_logged_and_dispatch_goes_on(self):
        self.decision["closing"] = True
        hook = mock.Mock(side_effect=RuntimeError("planner gone"))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            result = cli_wave._ask(self.a, "ctx", None, hook)
        self.assertEqual(result["dispatches"], [{"id": "t1"}])
        self.assertIn("swallowed in cli_wave.on_closing: RuntimeError: planner gone", err.getvalue())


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
            return real_run_slots(c, ask=ask, admit=admit, pool=pool, wait=fake_wait)

        a = types.SimpleNamespace(stage="stg", dir=self.w, max_dispatches=None, max_budget_usd=None, reexec=mock.Mock())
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
            mock.patch.object(cli_wave.metrics, "total_line"),
        ):
            rc = cli_wave.run_loop(a, c)
        self.assertEqual(rc, 0)
        self.assertEqual(waits, [0, 0])  # a re-exec was never called while the step was in flight
        self.assertEqual(rx.call_count, 1)  # then exactly once, after the step was recorded
        self.assertEqual(finished, [True])


class BaselineAtProcessStart(unittest.TestCase):
    """cli_wave.main takes the baseline before any command code runs, and run_loop compares with it: a tools change during planning or preflight re-execs."""

    def test_change_between_start_and_loop_reexecs(self):
        with tempfile.TemporaryDirectory() as root:
            tools = os.path.join(root, "tools")
            write(tools, "driver.py", "D = 1\n")
            execute = mock.Mock()
            driver_reexec.PENDING.clear()
            self.addCleanup(driver_reexec.PENDING.clear)

            def planning_then_loop(a, on_closing=None):
                write(tools, "driver.py", "D = 2\n")  # a sync while the phase is planned
                c = types.SimpleNamespace(log=os.path.join(root, ORCH_LOG), metrics=os.path.join(root, "metrics.jsonl"))
                return cli_wave.run_loop(Run.of(a).at(stage="f/phases/01-x"), c, on_closing)

            with (
                mock.patch.object(driver_reexec, "TOOLS_DIR", tools),
                mock.patch.object(cli_wave, "cmd_run", side_effect=planning_then_loop),
                mock.patch.object(cli_wave.lead_context, "check"),
                mock.patch.object(cli_wave.launcher_guard, "check", return_value=None),
                mock.patch.object(cli_wave, "_LiveEvents"),
                mock.patch.object(driver, "orch_inproc", return_value={"action": "done"}) as orch,
                mock.patch.object(driver, "run_slots", side_effect=lambda _c, ask, admit: ask()),
                mock.patch.object(driver_reexec, "reexec_now") as reexec,
            ):
                self.assertEqual(cli_wave.main(["run", "--stage", "f/phases/01-x", "--dir", root], reexec=execute), 0)
            reexec.assert_called_once_with(execute=execute)
            orch.assert_not_called()

    def test_the_wave_entry_wires_the_real_restart_in(self):
        with (
            tempfile.TemporaryDirectory() as root,
            mock.patch.object(sys, "argv", [os.path.join(TOOLS_DIR, "wave.py"), "status", "--stage", "s", "--dir", root]),
            mock.patch.object(sys, "path", list(sys.path)),
            mock.patch.dict(os.environ),
            mock.patch.object(cli_wave, "main", return_value=0) as main,
            self.assertRaises(SystemExit),
        ):
            runpy.run_path(sys.argv[0], run_name="__main__")
        self.assertIs(main.call_args.kwargs["reexec"], driver_reexec.replace_process)

    def test_a_loop_with_no_reexec_wired_in_blocks_on_a_merged_tools_change(self):
        with tempfile.TemporaryDirectory() as root:
            driver_reexec.PENDING["sha"] = "sha-new"
            self.addCleanup(driver_reexec.PENDING.clear)
            c = types.SimpleNamespace(log=os.path.join(root, ORCH_LOG), metrics=os.path.join(root, "metrics.jsonl"))
            with (
                mock.patch.object(cli_wave, "_LiveEvents"),
                mock.patch.object(driver, "run_slots", side_effect=lambda _c, ask, admit: ask()),
                mock.patch.object(cli_wave, "_blocked", return_value=EXIT_BLOCKED) as blocked,
                mock.patch.object(driver_reexec.os, "execve") as execve,
            ):
                self.assertEqual(cli_wave.run_loop(types.SimpleNamespace(stage="s", dir=root), c), EXIT_BLOCKED)
            blocked.assert_called_once()
            execve.assert_not_called()

    def test_a_sync_that_races_the_start_gives_no_baseline(self):
        with mock.patch.object(driver_reexec, "tools_fingerprint", side_effect=FileNotFoundError), contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(driver_reexec.start_baseline())


def _sync_tools(tools, text):
    """An install check stand-in: the sync writes TEXT into the installed tools, and the check passes."""

    def check(_a):
        write(tools, "driver.py", text)
        return

    return check


class FeatureRestartTest(unittest.TestCase):
    """_run_phase after a phase merge: an install sync that changed the installed tools re-execs the driver once, after the phase is marked done."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.tools = os.path.join(self.root, "tools")
        write(self.tools, "driver.py", "D = 1\n")
        patcher = mock.patch.object(driver_reexec, "TOOLS_DIR", self.tools)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.events = []
        folder = os.path.join(self.root, ".work", "feat", "phases", "01-first")
        os.makedirs(folder)
        with open(os.path.join(folder, "TASKS.md"), "w", encoding="utf-8") as fh:
            fh.write("# tasks\n")
        self.a = types.SimpleNamespace(dir=self.root, feature="feat", stage=None, reexec=self._record_exec)
        self.phase = {"dir": "01-first", "done_when": "true"}

    def _record_exec(self, argv, environ):
        self.events.append(("exec", argv))

    def run_phase(self, install):
        """Run one phase through _run_phase with every step faked; INSTALL stands in for install_check."""
        with (
            mock.patch.object(cli_feature, "_record_base"),
            mock.patch.object(cli_feature.cli_wave, "cmd_run", return_value=0),
            mock.patch.object(cli_feature, "manual_tag", return_value=None),
            mock.patch.object(cli_feature, "run_done_when", return_value=(True, "")),
            mock.patch.object(cli_feature, "mark_phase_done", side_effect=lambda *_args: self.events.append(("done",))),
            mock.patch.object(cli_feature.feature_install, "install_check_due", return_value=True),
            mock.patch.object(cli_feature.feature_install, "install_check", side_effect=install),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            return cli_feature._run_phase(self.a, self.phase)

    def test_sync_that_changed_tools_reexecs_once_after_mark_done(self):
        rc = self.run_phase(_sync_tools(self.tools, "D = 2\n"))
        self.assertIsNone(rc)
        self.assertEqual(self.events, [("done",), ("exec", list(sys.argv))])

    def test_unchanged_tools_do_not_reexec(self):
        rc = self.run_phase(lambda _a: None)
        self.assertIsNone(rc)
        self.assertEqual(self.events, [("done",)])

    def test_changed_tools_never_replace_a_process_with_no_reexec_wired_in(self):
        # a test process that ran the driver was replaced by a new test run in the driver's empty cwd: "0 tests ran" (L414)
        del self.a.reexec
        with mock.patch.object(driver_reexec.os, "execve") as execve:
            self.assertIsNone(self.run_phase(_sync_tools(self.tools, "D = 2\n")))
        execve.assert_not_called()
        self.assertEqual(self.events, [("done",)])

    def test_blocked_install_check_blocks_without_reexec(self):
        def failing_sync(_a):
            write(self.tools, "driver.py", "D = 2\n")  # the sync ran and changed the tools, but the check still fails
            return "installed pipeline older than repo: sync (...), then relaunch"

        rc = self.run_phase(failing_sync)
        self.assertEqual(rc, EXIT_BLOCKED)
        self.assertEqual(self.events, [("done",)])

    def test_relaunch_can_take_the_feature_lock_again(self):
        lock = os.path.join(self.root, "feature.lock")
        self.assertTrue(cli_wave.take_lock(lock))
        self.addCleanup(cli_wave.release_lock, lock)
        self.run_phase(_sync_tools(self.tools, "D = 2\n"))
        held = cli_wave_lock._HELD[lock]
        self.assertFalse(os.get_inheritable(held))  # the exec closes the lock fd
        os.close(cli_wave_lock._HELD.pop(lock))  # the exec's drop of a non-inheritable fd
        self.assertTrue(cli_wave.take_lock(lock))  # the relaunched process takes the feature lock again

    def test_tools_changed_before_the_install_check_reexec(self):
        self.a.tools_baseline = driver_reexec.start_baseline()
        write(self.tools, "driver.py", "D = 2\n")  # changed while the phase ran; the check itself syncs nothing
        self.assertIsNone(self.run_phase(lambda _a: None))
        self.assertEqual(self.events, [("done",), ("exec", list(sys.argv))])

    def test_last_phase_with_sync_does_not_loop(self):
        self.phase = {"dir": "99-finish", "done_when": "true"}  # the closing phase: the last row of the plan
        self.run_phase(_sync_tools(self.tools, "D = 2\n"))
        rc = self.run_phase(_sync_tools(self.tools, "D = 2\n"))  # the relaunch: the sync leaves the tools as they are
        self.assertIsNone(rc)
        self.assertEqual([e for e in self.events if e[0] == "exec"], [("exec", list(sys.argv))])

    def test_fingerprint_ignores_bytecode(self):
        before = driver_reexec.tools_fingerprint()
        write(self.tools, "__pycache__/driver.cpython-312.pyc", "bytecode\n")
        write(self.tools, "stale.pyc", "bytecode\n")
        self.assertEqual(driver_reexec.tools_fingerprint(), before)


if __name__ == "__main__":
    unittest.main()
