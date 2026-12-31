"""install_gate: a driver holds the gate while it runs, stops at its next safe point when a sync waits, and restarts after the sync wrote the tools."""

import contextlib
import fcntl
import io
import os
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_wave, driver_reexec, feature_install, install_gate
from pipeline.configuration import ENV_AGENT_SESSION, INSTALL_GATE_LOCK, INSTALL_MANIFEST, INSTALL_REQUEST_LOCK, INSTALL_SYNC_REEXEC, REEXEC_ENV


class InstallGateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name
        self.addCleanup(install_gate.leave)
        Path(self.home, INSTALL_MANIFEST).touch()

    def _hold(self, name):
        """The exclusive lock a sync takes on NAME, on its own open file."""
        f = open(os.path.join(self.home, name), "a")
        self.addCleanup(f.close)
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f

    def _gate_free(self):
        try:
            self._hold(INSTALL_GATE_LOCK).close()
        except BlockingIOError:
            return False
        return True

    def test_a_running_driver_keeps_a_sync_out_until_it_leaves(self):
        self.assertFalse(install_gate.enter(home=self.home))
        self.assertFalse(self._gate_free())
        install_gate.leave()
        self.assertTrue(self._gate_free())

    def test_a_home_no_sync_wrote_has_no_gate(self):
        os.remove(os.path.join(self.home, INSTALL_MANIFEST))
        self.assertFalse(install_gate.enter(home=self.home))
        self.assertEqual(os.listdir(self.home), [])
        self.assertFalse(install_gate.sync_waits(self.home))

    def test_a_restarted_driver_waits_for_the_sync_and_reports_it(self):
        request = self._hold(INSTALL_REQUEST_LOCK)
        timer = threading.Timer(0.2, request.close)  # the sync ends
        timer.start()
        self.addCleanup(timer.join)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertTrue(install_gate.enter(home=self.home))
        self.assertIn("waiting", out.getvalue())
        self.assertFalse(self._gate_free())

    def test_a_child_of_a_driver_does_not_queue_behind_the_sync(self):
        self._hold(INSTALL_REQUEST_LOCK)  # the sync waits for the driver, which waits for this child
        self.assertFalse(install_gate.enter(queue=False, home=self.home))

    def test_sync_waits_only_while_a_sync_holds_the_request(self):
        install_gate.enter(home=self.home)
        self.assertFalse(install_gate.sync_waits(self.home))
        request = self._hold(INSTALL_REQUEST_LOCK)
        self.assertTrue(install_gate.sync_waits(self.home))
        request.close()
        self.assertFalse(install_gate.sync_waits(self.home))

    def test_the_gate_is_open_for_the_drivers_own_sync_only(self):
        install_gate.enter(home=self.home)
        seen = []

        def run(cmd, **kw):
            seen.append((cmd, self._gate_free()))
            return subprocess.CompletedProcess(cmd, int(cmd == "check" and len(seen) == 1), "", "")

        cfg = {"pipeline_install_check": "check", "pipeline_install_sync": "sync", "branch_work": "stage/{feature}", "branch_release": "master"}
        a = types.SimpleNamespace(dir=self.home, feature="f", stage="f")
        with mock.patch.object(feature_install, "project", return_value=cfg), mock.patch.object(feature_install, "repo_dir", return_value=self.home):
            self.assertIsNone(feature_install.install_check(a, run=run))
        self.assertEqual(seen, [("check", False), ("sync", True), ("check", False)])
        self.assertFalse(self._gate_free())

    def test_the_parent_holds_the_gate_during_a_fixer_run_only(self):
        during = []
        with mock.patch.object(install_gate.enter, "__kwdefaults__", {"queue": True, "home": self.home}):
            fixer = install_gate.held_during(
                lambda work_dir: lambda *run: during.append((work_dir, run[1], self._gate_free())), changed=lambda: False, restart=mock.Mock()
            )("/w")
            self.assertTrue(self._gate_free())
            fixer("s", ["ask-1"], [])
        self.assertEqual(during, [("/w", ["ask-1"], False)])
        self.assertTrue(self._gate_free())

    def test_the_parent_restarts_before_a_fixer_run_when_the_tools_changed(self):
        class Restarted(Exception):
            pass

        ran = []
        restart = mock.Mock(side_effect=Restarted)
        with mock.patch.object(install_gate.enter, "__kwdefaults__", {"queue": True, "home": self.home}):
            fixer = install_gate.held_during(lambda _dir: lambda *run: ran.append(run), changed=lambda: True, restart=restart)("/w")
            with self.assertRaises(Restarted):
                fixer("s", ["ask-1"], [])
            self.assertEqual(ran, [])
            self.assertTrue(self._gate_free())
            fixer("s", ["ask-1"], [], "another approach")  # an extra attempt goes on: a restart would lose it
        self.assertEqual(len(ran), 1)
        restart.assert_called_once()

    def test_a_run_inside_an_agent_session_neither_queues_nor_restarts_for_a_sync(self):
        self._hold(INSTALL_REQUEST_LOCK)
        install_gate.enter(queue=False, home=self.home)
        self.assertFalse(install_gate.sync_waits(self.home))  # it would restart forever: it never waits for the sync

    def test_the_driver_starts_nothing_new_and_restarts_while_a_sync_waits(self):
        self.addCleanup(driver_reexec.PENDING.clear)
        a = types.SimpleNamespace(stage="s", dir=self.home)
        execute = mock.Mock()
        env: dict[str, str] = {}
        with (
            mock.patch.object(install_gate, "sync_waits", return_value=True),
            mock.patch.object(driver_reexec, "tools_changed_since", return_value=False),
            mock.patch.object(cli_wave.driver, "orch_inproc") as decide,
        ):
            self.assertEqual(cli_wave._ask(a, None, tools_baseline="x"), {"action": "reexec"})
        decide.assert_not_called()
        self.assertTrue(driver_reexec.reexec_now(execute=execute, environ=env, argv=["wave.py"]))
        self.assertEqual(env[REEXEC_ENV], INSTALL_SYNC_REEXEC)


class EntryPointTest(unittest.TestCase):
    """The installed wave.py and plan.py use the gate of their own pipeline home."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.env = {**os.environ, "PIPELINE_HOME": str(self.home), "HOME": str(self.home)}
        (self.home / INSTALL_MANIFEST).touch()
        self.tools = Path(__file__).resolve().parents[1]

    def _run(self, script, *args):
        subprocess.run([sys.executable, "-I", str(self.tools / script), *args], cwd=self.home, env=self.env, capture_output=True, timeout=60, check=False)
        return (self.home / INSTALL_GATE_LOCK).exists()

    def test_runs_take_the_gate(self):
        for script, *args in (("wave.py", "run", "no-such", "--no-fixer"), ("wave.py", "plan-early"), ("plan.py", "run")):
            with self.subTest(script=script, args=args):
                (self.home / INSTALL_GATE_LOCK).unlink(missing_ok=True)
                self.assertTrue(self._run(script, *args))

    def test_a_run_of_an_agent_session_does_not_queue_behind_a_sync(self):
        self.env[ENV_AGENT_SESSION] = "1"
        with open(self.home / INSTALL_REQUEST_LOCK, "a") as request:
            fcntl.flock(request, fcntl.LOCK_EX)
            for script, *args in (("wave.py", "run", "no-such", "--no-fixer"), ("plan.py", "run")):
                with self.subTest(script=script):
                    (self.home / INSTALL_GATE_LOCK).unlink(missing_ok=True)
                    self.assertTrue(self._run(script, *args))  # a queued run would hit the time limit

    def test_reads_and_dry_runs_do_not(self):
        for script, *args in (("wave.py", "status", "--stage", "s"), ("wave.py", "run", "no-such", "--dry-run"), ("plan.py", "check", "--stage", "s")):
            with self.subTest(script=script, args=args):
                self.assertFalse(self._run(script, *args))


if __name__ == "__main__":
    unittest.main()
