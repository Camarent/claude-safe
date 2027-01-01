"""Fixer launch of a run: a real child driver (a fake script, no model) under the pause hook with an injected fake fixer; the no-fixer cases and the signal forwarding; wave.py with the dry-run flag starts no child."""

import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import fixer_launch
from pipeline.configuration import ENV_FIXER_CHILD, EXIT_BLOCKED, EXIT_OK, FIX_REPORT_NAME, FIXER_KEY, FIXES_DIR, ORCH_LOG, WORK_DIR

WAVE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "wave.py")
FIXED_HEADER = "ask id: blocked\nstep: blocked\ncause: code\nstatus: fixed\nproof command: pytest\n\nbody\n"
# the fake child driver: the first run writes a feature BLOCKED.md and exits blocked, the relaunch exits ok
CHILD_SCRIPT = f"""import os, sys
log = "runs.log"
n = os.path.getsize(log) if os.path.exists(log) else 0
open(log, "a").write("run\\n")
if n == 0:
    os.makedirs(os.path.join(".work", "F"), exist_ok=True)
    open(os.path.join(".work", "F", "BLOCKED.md"), "w").write("blocked: dev asked\\n")
    sys.exit({EXIT_BLOCKED})
sys.exit(0)
"""


class FakeFixer:
    """Records each call and writes a valid fixed report for each ask, as the fixer agent would."""

    def __init__(self):
        self.calls = []

    def __call__(self, stage, asks, reports, brief=""):
        self.calls.append((stage, list(asks)))
        for path in reports:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(FIXED_HEADER)
        return


class FakeProc:
    """A child stand-in: wait() returns CODE; SIGNAL_TO_SELF is sent to this process first (as a real signal) so the parent handler runs."""

    def __init__(self, code=EXIT_OK, signal_to_self=None):
        self.code = code
        self.signal_to_self = signal_to_self
        self.signals = []

    def wait(self):
        if self.signal_to_self is not None:
            os.kill(os.getpid(), self.signal_to_self)
        return self.code

    def send_signal(self, signum):
        self.signals.append(signum)


class LaunchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = tmp.name
        self.script = os.path.join(self.repo, "child.py")
        with open(self.script, "w", encoding="utf-8") as fh:
            fh.write(CHILD_SCRIPT)
        self.stage = os.path.join(self.repo, WORK_DIR, "F")

    def _write_project(self, cfg):
        with open(os.path.join(self.repo, "pipeline.local.json"), "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)

    def test_block_runs_fixer_once_and_relaunches_child(self):
        fixer = FakeFixer()
        code = fixer_launch.launch(["run", "F", "--dir", self.repo], self.script, {}, make_fixer=lambda cwd: fixer)
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(fixer.calls, [(self.stage, ["blocked"])])
        with open(os.path.join(self.repo, "runs.log"), encoding="utf-8") as fh:
            self.assertEqual(fh.read().count("run"), 2)

    def test_launch_wires_the_retry_writer_into_the_hook(self):
        # the block names a known step: the fallback ask "blocked" gets no retry, so the retry writer would not run
        os.makedirs(self.stage, exist_ok=True)
        with open(os.path.join(self.stage, ORCH_LOG), "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"ev": "start", "task": "T1"}) + "\n")
        with open(self.script, "w", encoding="utf-8") as fh:
            fh.write(CHILD_SCRIPT.replace("blocked: dev asked", "T1: dev asked"))
        retry_dirs, retry_calls = [], []

        def make_retry(work_dir):
            retry_dirs.append(work_dir)

            def retry(folder, ask, note):
                retry_calls.append((folder, ask))
                return True, ""

            return retry

        fixer = FakeFixer()
        code = fixer_launch.launch(["run", "F", "--dir", self.repo], self.script, {}, make_fixer=lambda cwd: fixer, make_retry=make_retry)
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(retry_dirs, [self.repo])
        self.assertEqual(retry_calls, [(self.stage, "T1")])

    def test_relative_script_path_reaches_child_in_dir_folder(self):
        fixer = FakeFixer()
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(other.name)
        relative = os.path.relpath(self.script, other.name)
        self.assertFalse(os.path.isabs(relative))
        code = fixer_launch.launch(["run", "F", "--dir", self.repo], relative, {}, make_fixer=lambda cwd: fixer)
        self.assertEqual(code, EXIT_OK)
        with open(os.path.join(self.repo, "runs.log"), encoding="utf-8") as fh:
            self.assertEqual(fh.read().count("run"), 2)

    def _spawn_recorder(self):
        spawned = []

        def spawn(cmd, **kw):
            spawned.append((cmd, kw["cwd"]))
            return FakeProc(code=EXIT_OK)

        return spawned, spawn

    def test_child_runs_isolated_on_the_script(self):
        spawned, spawn = self._spawn_recorder()
        fixer_launch.launch(["run", "F", "--dir", self.repo], self.script, {}, spawn=spawn, make_fixer=lambda cwd: FakeFixer())
        cmd, _ = spawned[0]
        self.assertEqual(cmd[1:3], ["-I", os.path.abspath(self.script)])

    def test_relative_dir_reaches_child_as_the_absolute_folder(self):
        for form in ("split", "equals"):
            with self.subTest(form=form):
                self._check_relative_dir(form)

    def _check_relative_dir(self, form):
        parent = os.path.dirname(self.repo)
        rel = os.path.basename(self.repo)
        dir_args = ["--dir", rel] if form == "split" else [f"--dir={rel}"]
        spawned, spawn = self._spawn_recorder()
        made = []

        def make_fixer(cwd):
            made.append(cwd)
            return FakeFixer()

        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(parent)
        fixer_launch.launch(["run", "F", *dir_args], self.script, {}, spawn=spawn, make_fixer=make_fixer)
        cmd, cwd = spawned[0]
        child_dir = cmd[cmd.index("--dir") + 1] if form == "split" else cmd[-1].split("=", 1)[1]
        self.assertTrue(os.path.isabs(child_dir))
        self.assertEqual(os.path.realpath(os.path.join(cwd, child_dir)), os.path.realpath(self.repo))
        self.assertTrue(os.path.isabs(made[0]))
        self.assertEqual(os.path.realpath(made[0]), os.path.realpath(self.repo))

    def test_fixer_report_path_is_in_the_dir_argument(self):
        fixer = FakeFixer()
        fixer_launch.launch(["run", "F", "--dir", self.repo], self.script, {}, make_fixer=lambda cwd: fixer)
        report = os.path.join(self.stage, FIXES_DIR, FIX_REPORT_NAME.format(ask_id="blocked"))
        self.assertTrue(os.path.isfile(report))

    def _assert_no_fixer(self, args, environ=None, cfg=None):
        spawned, made = [], []

        def spawn(cmd, **kw):
            spawned.append(cmd)
            return FakeProc(code=EXIT_BLOCKED)

        def make_fixer(cwd):
            made.append(cwd)
            return FakeFixer()

        if cfg is not None:
            self._write_project(cfg)
        code = fixer_launch.launch(args, self.script, environ or {}, spawn=spawn, make_fixer=make_fixer)
        self.assertIsNone(code)
        self.assertEqual(spawned, [])
        self.assertEqual(made, [])

    def test_marker_set_starts_no_fixer(self):
        self._assert_no_fixer(["run", "F", "--dir", self.repo], environ={ENV_FIXER_CHILD: "1"})

    def test_no_fixer_option_starts_no_fixer(self):
        self._assert_no_fixer(["run", "F", "--dir", self.repo, "--no-fixer"])

    def test_dry_run_starts_no_fixer(self):
        self._assert_no_fixer(["run", "F", "--dir", self.repo, "--dry-run"])

    def test_disabled_fixer_setting_starts_no_fixer(self):
        self._assert_no_fixer(["run", "F", "--dir", self.repo], cfg={FIXER_KEY: {"enabled": False, "max_runs": 2}})

    def test_no_stage_name_starts_no_fixer(self):
        self._assert_no_fixer(["status", "--dir", self.repo])

    def test_sigterm_to_parent_reaches_child(self):
        procs = []

        def spawn(cmd, **kw):
            procs.append(FakeProc(code=EXIT_OK, signal_to_self=signal.SIGTERM))
            return procs[-1]

        code = fixer_launch.launch(["run", "F", "--dir", self.repo], self.script, {}, spawn=spawn, make_fixer=lambda cwd: FakeFixer())
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(procs[0].signals, [signal.SIGTERM])


class WaveDryRunTests(unittest.TestCase):
    def test_wave_dry_run_starts_no_child(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        real_popen = subprocess.Popen
        child_calls = []

        def trap(cmd, *args, **kwargs):
            if isinstance(cmd, (list, tuple)) and len(cmd) > 1 and cmd[1] == WAVE:
                child_calls.append(list(cmd))
            return real_popen(cmd, *args, **kwargs)

        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        argv = [WAVE, "run", "F", "--dry-run", "--dir", tmp.name]
        with (
            mock.patch.object(sys, "argv", argv),
            mock.patch("subprocess.Popen", trap),
            mock.patch.dict(os.environ),  # wave.py marks its process as a driver run
            self.assertRaises(SystemExit),
        ):
            import runpy

            runpy.run_path(WAVE, run_name="__main__")
        self.assertEqual(child_calls, [])


if __name__ == "__main__":
    unittest.main()
