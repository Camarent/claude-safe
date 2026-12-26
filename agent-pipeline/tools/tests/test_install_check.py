"""pipeline_install_check: after a phase merge the driver runs the setting; a nonzero exit blocks before the next phase.

install_check takes an injected runner; the _run_phase cases patch its collaborators (planning, the stage run, done_when, the
phase state) so only the order of the steps is under test.
"""

import contextlib
import fcntl
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_feature, cli_wave, cli_wave_lock, driver_probe, feature_install
from pipeline import plan_files as pf
from pipeline.configuration import STAGE_LOCK, WORK_DIR

REPO = Path(__file__).resolve().parents[3]
CFG_KEY = "pipeline_install_check"
SYNC_KEY = "pipeline_install_sync"


def _cfg(command, sync=None):
    return {"pipeline_install_check": command, "pipeline_install_sync": sync, "branch_work": "stage/{feature}", "branch_release": "master"}


def _done(rc, out="", err=""):
    return subprocess.CompletedProcess("x", rc, out, err)


def _phase(d, status):
    return {"dir": d, "status": status, "depends": [], "goal": d, "done_when": "true"}


class InstallCheckFunctionTests(unittest.TestCase):
    def setUp(self):
        self.a = types.SimpleNamespace(dir="/unused", feature="f", stage="f")
        p = mock.patch.object(feature_install, "repo_dir", return_value="/unused/repo")
        p.start()
        self.addCleanup(p.stop)

    def _check(self, command, run, sync=None):
        with mock.patch.object(feature_install, "project", return_value=_cfg(command, sync)):
            return feature_install.install_check(self.a, run=run)

    def _git_repo(self, branches):
        """A repo with one commit on master and each of BRANCHES; HEAD on master."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = tmp.name
        subprocess.run(["git", "init", "-q", d], check=True)
        subprocess.run(["git", "-C", d, "symbolic-ref", "HEAD", "refs/heads/master"], check=True)
        subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "init"], check=True)
        for b in branches:
            subprocess.run(["git", "-C", d, "branch", b], check=True)
        return d

    def test_setting_off_runs_nothing(self):
        run = mock.Mock()
        self.assertIsNone(self._check(None, run))
        run.assert_not_called()

    def test_exit_0_is_none(self):
        run = mock.Mock(return_value=subprocess.CompletedProcess("x", 0, "ok\n", ""))
        self.assertIsNone(self._check("check", run))
        run.assert_called_once()

    def test_nonzero_exit_returns_block_text_with_last_lines(self):
        out = "\n".join(f"line {i}" for i in range(8))
        run = mock.Mock(return_value=subprocess.CompletedProcess("x", 1, out, "boom\n"))
        text = self._check("check", run) or ""
        self.assertNotEqual(text, "")
        self.assertIn("installed pipeline older than repo: sync (scripts/sync-claude-config.sh --apply), then relaunch", text)
        self.assertIn("boom", text)
        self.assertNotIn("line 0", text)  # only the last 5 output lines
        self.assertIn("line 7", text)

    def test_work_branch_placeholder_is_replaced(self):
        run = mock.Mock(return_value=subprocess.CompletedProcess("x", 0, "", ""))
        self._check("scripts/sync-claude-config.sh --compare {work_branch}", run)
        self.assertEqual(run.call_args.args[0], "scripts/sync-claude-config.sh --compare stage/f")

    def _failing_check_text(self, head_branch):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        subprocess.run(["git", "init", "-q", tmp.name], check=True)
        subprocess.run(["git", "-C", tmp.name, "symbolic-ref", "HEAD", f"refs/heads/{head_branch}"], check=True)
        run = mock.Mock(return_value=subprocess.CompletedProcess("x", 1, "", "boom\n"))
        with mock.patch.object(feature_install, "repo_dir", return_value=tmp.name):
            return self._check("check", run) or ""

    def test_stage_branch_checked_out_adds_ref_to_the_sync_hint(self):
        text = self._failing_check_text("stage/f")
        self.assertIn("sync (scripts/sync-claude-config.sh --apply --ref stage/f), then relaunch", text)

    def test_master_checked_out_keeps_the_sync_hint(self):
        text = self._failing_check_text("master")
        self.assertIn("sync (scripts/sync-claude-config.sh --apply), then relaunch", text)
        self.assertNotIn("--ref", text)

    def test_repo_pipeline_json_sets_the_compare_check(self):
        data = json.loads((REPO / "pipeline.json").read_text(encoding="utf-8"))
        # null is temporary: pipeline.json sets the check to null until 08-finish (commit 309107b).
        self.assertIn(data[CFG_KEY], (None, "scripts/sync-claude-config.sh --compare {work_branch}"))

    def test_repo_pipeline_json_sets_the_sync(self):
        data = json.loads((REPO / "pipeline.json").read_text(encoding="utf-8"))
        self.assertEqual(data[SYNC_KEY], "scripts/sync-claude-config.sh --apply --ref {work_branch}")

    def test_unset_sync_runs_the_check_once(self):
        run = mock.Mock(return_value=_done(1))
        self._check("check", run)
        self.assertEqual(run.call_count, 1)

    def test_failed_check_runs_sync_then_checks_again(self):
        d = self._git_repo(["stage/f"])
        run = mock.Mock(side_effect=[_done(1), _done(0), _done(0)])
        with mock.patch.object(feature_install, "repo_dir", return_value=d):
            self.assertIsNone(self._check("check {work_branch}", run, "sync {work_branch}"))
        self.assertEqual([c.args[0] for c in run.call_args_list], ["check stage/f", "sync stage/f", "check stage/f"])

    def test_failed_sync_blocks_with_its_output(self):
        run = mock.Mock(side_effect=[_done(1), _done(2, "", "sync broke\n")])
        text = self._check("check", run, "sync") or ""
        self.assertIn("installed pipeline older than repo: sync (scripts/sync-claude-config.sh --apply), then relaunch", text)
        self.assertIn("sync broke", text)
        self.assertEqual(run.call_count, 2)

    def test_check_still_failing_after_sync_blocks(self):
        run = mock.Mock(side_effect=[_done(1), _done(0), _done(1, "", "still old\n")])
        text = self._check("check", run, "sync") or ""
        self.assertIn("still old", text)
        self.assertEqual(run.call_count, 3)

    def test_gone_work_branch_uses_the_release_branch(self):
        d = self._git_repo([])
        run = mock.Mock(side_effect=[_done(1), _done(0), _done(0)])
        with mock.patch.object(feature_install, "repo_dir", return_value=d):
            self.assertIsNone(self._check("check {work_branch}", run, "sync --ref {work_branch}"))
        self.assertEqual([c.args[0] for c in run.call_args_list], ["check master", "sync --ref master", "check master"])


class RunPhaseInstallCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        tasks = os.path.join(self.tmp, "TASKS.md")
        Path(tasks).write_text("# tasks\n", encoding="utf-8")
        self.a = types.SimpleNamespace(dir=self.tmp, feature="f", stage="f", dry_run=False)
        self.cmd_run = mock.Mock(return_value=0)
        self.mark = mock.Mock()
        self.block = mock.Mock(return_value=4)
        self.check = mock.Mock(return_value=None)
        self.phases: list[dict] = []
        patches = {
            "_record_base": mock.patch.object(cli_feature, "_record_base"),
            "cmd_run": mock.patch.object(cli_feature.cli_wave, "cmd_run", self.cmd_run),
            "run_done_when": mock.patch.object(cli_feature, "run_done_when", return_value=(True, "")),
            "mark_phase_done": mock.patch.object(cli_feature, "mark_phase_done", self.mark),
            "block": mock.patch.object(cli_feature, "block", self.block),
            "install_check": mock.patch.object(feature_install, "install_check", self.check),
            "tasks_path": mock.patch.object(pf, "tasks_path", return_value=tasks),
            "read_phases": mock.patch.object(pf, "read_phases", side_effect=lambda *_: self.phases),
        }
        for p in patches.values():
            p.start()
            self.addCleanup(p.stop)

    def test_no_next_phase_skips_the_check(self):
        # the phase run is marked done by mark_phase_done (mocked): the state after it has no open phase left
        self.phases = [_phase("01-a", "done"), _phase("02-b", "done")]
        self.assertIsNone(cli_feature._run_phase(self.a, _phase("02-b", "open")))
        self.mark.assert_called_once()
        self.check.assert_not_called()

    def test_check_passes_next_phase_runs(self):
        self.phases = [_phase("01-a", "done"), _phase("02-b", "open")]
        self.assertIsNone(cli_feature._run_phase(self.a, _phase("01-a", "open")))
        self.check.assert_called_once_with(self.a)
        self.block.assert_not_called()

    def test_last_phase_runs_the_check_when_sync_is_set(self):
        with open(os.path.join(self.tmp, "pipeline.json"), "w", encoding="utf-8") as f:
            json.dump({SYNC_KEY: "scripts/sync-claude-config.sh --apply --ref {work_branch}"}, f)
        self.phases = [_phase("01-a", "done")]
        self.assertIsNone(cli_feature._run_phase(self.a, _phase("01-a", "open")))
        self.check.assert_called_once_with(self.a)

    def test_check_fails_blocks_and_keeps_phase_done(self):
        self.phases = [_phase("01-a", "done"), _phase("02-b", "open")]
        self.check.return_value = "installed pipeline older than repo: sync (scripts/sync-claude-config.sh --apply), then relaunch\nx"
        rc = cli_feature._run_phase(self.a, _phase("01-a", "open"))
        self.assertEqual(rc, 4)
        self.block.assert_called_once_with(self.a, self.check.return_value)
        self.mark.assert_called_once()  # the phase stays done: the relaunch continues with 02-b


class OtherDriverTests(unittest.TestCase):
    """driver_probe.other_driver: a live driver of another stage (its wave.lock flock-held) is a rival of the install check."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _lock(self, stage, held=True):
        path = Path(self.tmp, WORK_DIR, stage, STAGE_LOCK)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
        if held:  # flock is per open file description: a second fd in this process sees the conflict, as another driver would
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.addCleanup(os.close, fd)
        else:
            os.close(fd)
        return path

    def test_held_lock_of_other_stage_is_a_rival(self):
        self._lock("other", held=True)
        self.assertEqual(driver_probe.other_driver(self.tmp, "mine"), "other")

    def test_free_lock_is_no_rival_and_the_probe_takes_nothing(self):
        path = self._lock("other", held=False)
        self.assertIsNone(driver_probe.other_driver(self.tmp, "mine"))
        self.assertTrue(path.exists())  # the probe creates no file ...
        fd = os.open(path, os.O_RDWR)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)  # ... and leaves no lock behind

    def test_own_stage_and_its_phases_do_not_count(self):
        self._lock("mine", held=True)
        self._lock("mine/phases/01-a", held=True)
        self.assertIsNone(driver_probe.other_driver(self.tmp, "mine"))

    def test_phase_stage_of_another_feature_is_found(self):
        self._lock("feat/phases/01-a", held=True)
        self.assertEqual(driver_probe.other_driver(self.tmp, "mine"), "feat/phases/01-a")

    def test_no_work_dir_is_no_rival(self):
        self.assertIsNone(driver_probe.other_driver(self.tmp, "mine"))

    def test_driver_retries_past_a_probe_holding_the_lock_shared(self):
        path = Path(self.tmp, "wave.lock")
        real_flock = fcntl.flock
        calls = []

        def probe_first(fd, op):  # the first attempt meets other_driver's shared probe, the next ones find the lock free
            calls.append(op)
            if len(calls) == 1:
                raise BlockingIOError(11, "probe holds the lock shared")
            return real_flock(fd, op)

        with mock.patch.object(cli_wave_lock.fcntl, "flock", side_effect=probe_first), mock.patch.object(cli_wave_lock.time, "sleep") as sleep:
            self.assertTrue(cli_wave.take_lock(str(path)))
        self.addCleanup(cli_wave.release_lock, str(path))
        self.assertEqual(len(calls), 2)
        sleep.assert_called_once()

    def test_install_check_skips_while_other_driver_runs(self):
        self._lock("other", held=True)
        self._lock("mine", held=True)  # own lock: not a reason to skip
        a = types.SimpleNamespace(dir=self.tmp, feature="mine", stage="mine")
        run = mock.Mock()
        out = io.StringIO()
        with mock.patch.object(feature_install, "project", return_value=_cfg("scripts/sync-claude-config.sh --compare")), contextlib.redirect_stdout(out):
            self.assertIsNone(feature_install.install_check(a, run=run))
        run.assert_not_called()
        self.assertEqual(out.getvalue(), "install check skipped: driver of other running\n")

    def test_install_check_runs_when_no_other_driver(self):
        self._lock("mine", held=True)  # only our own lock
        a = types.SimpleNamespace(dir=self.tmp, feature="mine", stage="mine")
        run = mock.Mock(return_value=subprocess.CompletedProcess("x", 0, "", ""))
        with mock.patch.object(feature_install, "project", return_value=_cfg("check")), mock.patch.object(feature_install, "repo_dir", return_value=self.tmp):
            self.assertIsNone(feature_install.install_check(a, run=run))
        run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
