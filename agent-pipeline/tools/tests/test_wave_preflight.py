"""cs-wave runs the env preflight before the loop: problems -> printed, BLOCKED.md, exit 4; none -> the loop runs; a raising probe -> logged, run goes on."""

import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, cli_wave, driver, launcher_guard, pr_mode, pr_ops
from pipeline import preflight as pf
from pipeline.configuration import ENV_CLAUDE_FLAGS, PERMISSION_MODE_AUTO, PERMISSION_MODE_DEFAULT, PERMISSION_MODE_FLAG
from tests.isolated import isolate_cwd
from tests.support.tmpdirs import tracked_mkdtemp

MISSING_BIN = "no-such-binary-for-wave-preflight"
NEEDS_MISSING_BIN = f"Goal: x\nNeeds: bin:{MISSING_BIN}\nDone: ok\n"
NO_NEEDS = "Goal: x\nDone: ok\n"


def roomy_free(_path):
    return 1 << 40


class WavePreflightTest(unittest.TestCase):
    def setUp(self):
        isolate_cwd(self)
        smoke = mock.patch.object(cli_wave, "GATE_SMOKE_MODULES", ())  # no real gate-env (uv) import in these wave-flow tests
        smoke.start()
        self.addCleanup(smoke.stop)
        orig_run = pf.run

        def run_roomy(*args, **kw):  # the real disk probe would make these tests host-dependent
            kw.setdefault("free_bytes", roomy_free)
            return orig_run(*args, **kw)

        roomy = mock.patch.object(pf, "run", run_roomy)
        roomy.start()
        self.addCleanup(roomy.stop)
        for gh_probe in (
            mock.patch.object(pr_mode, "gh_auth", return_value=None),
            mock.patch.object(pr_ops, "stage_pr_merged", return_value=False),
        ):  # no real gh: its `gh send-telemetry` child outlives the run and the file
            gh_probe.start()
            self.addCleanup(gh_probe.stop)
        self.d = tracked_mkdtemp()
        self.w = f"{self.d}/.work/s"
        os.makedirs(self.w)
        self.script, self.claude = [], []
        self._o, self._i, self._c = driver.orch, driver.orch_inproc, claude.run_claude
        driver.orch, driver.orch_inproc, claude.run_claude = self.fake_orch, self.fake_orch, self.fake_claude

    def tearDown(self):
        driver.orch, driver.orch_inproc, claude.run_claude = self._o, self._i, self._c

    def fake_orch(self, cmd, stage, stage_dir, *extra):
        if cmd == "next":
            return self.script.pop(0)
        return {"recorded": extra[1], "verdict": "DONE"}

    def fake_claude(self, args, cwd, timeout, done_file=None, env_extra=None, pgid_file=None):
        self.claude.append(args)
        return mock.Mock(text="VERDICT: DONE", cost=0.5)

    def write_task(self, text):
        Path(self.w, "task-1.md").write_text(text, encoding="utf-8")

    def run_w(self):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = cli_wave.main(["run", "--stage", "s", "--dir", self.d])
        return rc, out.getvalue()

    def test_problem_prints_it_writes_blocked_and_exits_4_without_the_loop(self):
        self.write_task(NEEDS_MISSING_BIN)
        self.script = [{"action": "done", "message": "ok"}]
        with mock.patch.object(cli_wave, "run_loop", side_effect=AssertionError("loop ran")) as loop:
            rc, out = self.run_w()
        self.assertEqual(rc, 4)
        self.assertIn(f"binary not on PATH: {MISSING_BIN}", out)
        self.assertIn(f"fix: install {MISSING_BIN}", out)
        blocked = Path(self.w, pf.BLOCKED_FILE).read_text(encoding="utf-8")
        self.assertIn(f"binary not on PATH: {MISSING_BIN}", blocked)
        loop.assert_not_called()
        self.assertEqual(self.claude, [])

    def test_no_problem_runs_the_loop_as_before(self):
        self.write_task(NO_NEEDS)
        self.script = [{"action": "done", "message": "ok"}]
        with mock.patch.object(cli_wave, "run_loop", wraps=cli_wave.run_loop) as loop:
            rc, _ = self.run_w()
        self.assertEqual(rc, 0)
        loop.assert_called_once()
        self.assertFalse(os.path.exists(Path(self.w, pf.BLOCKED_FILE)))

    def test_raising_probe_is_logged_and_the_run_goes_on(self):
        self.write_task(NO_NEEDS)
        self.script = [{"action": "done", "message": "ok"}]
        err = io.StringIO()
        with mock.patch.object(pf, "run", side_effect=RuntimeError("probe broke")), mock.patch("sys.stderr", err):
            rc, _ = self.run_w()
        self.assertEqual(rc, 0)
        self.assertIn("swallowed in cli_wave.env_preflight: RuntimeError: probe broke", err.getvalue())

    def test_driver_smoke_runs_gate_env_and_a_failing_import_blocks_before_the_loop(self):
        # the setUp patch is undone here: the driver must pass its real GATE_SMOKE_MODULES to the env probe
        self.write_task(NO_NEEDS)
        self.script = [{"action": "done", "message": "ok"}]
        open(os.path.join(cli_wave.repo_path(self.d), "pyproject.toml"), "w", encoding="utf-8").close()  # a Python repo: the smoke runs
        real_run, seen = pf.run, []

        def failing_runner(argv):
            seen.append(list(argv))
            return 1, "ModuleNotFoundError"

        def run_with_failing_runner(*args, **kw):
            kw["runner"] = failing_runner
            return real_run(*args, **kw)

        with (
            mock.patch.object(cli_wave, "GATE_SMOKE_MODULES", ("pytest",)),
            mock.patch.object(pf, "run", side_effect=run_with_failing_runner),
            mock.patch.object(cli_wave, "run_loop", side_effect=AssertionError("loop ran")) as loop,
        ):
            rc, out = self.run_w()
        self.assertEqual(rc, 4)
        self.assertTrue(seen, "the driver never ran the gate-env smoke")
        self.assertIn("import pytest", seen[0])
        self.assertIn("gate module not importable: pytest", out)
        self.assertIn("gate module not importable: pytest", Path(self.w, pf.BLOCKED_FILE).read_text(encoding="utf-8"))
        loop.assert_not_called()
        self.assertEqual(self.claude, [])


LAUNCHER = "python3 -I scripts/pipeline_auto.py"
AUTO_FLAG = f"{PERMISSION_MODE_FLAG} {PERMISSION_MODE_AUTO}"


class LauncherGuardTest(unittest.TestCase):
    """A bare `cs-wave run` is refused in a repo that names a launcher, unless the auto flags are set; preview, status and repos without the key pass."""

    def setUp(self):
        isolate_cwd(self)
        self.d = tracked_mkdtemp()

    def test_bare_run_is_refused_and_names_the_launcher(self):
        msg = launcher_guard.check({"launcher": LAUNCHER}, {}, "run", False)
        assert msg is not None
        self.assertIn(LAUNCHER, msg)

    def test_auto_flags_in_env_let_the_run_go_on(self):
        self.assertIsNone(launcher_guard.check({"launcher": LAUNCHER}, {ENV_CLAUDE_FLAGS: AUTO_FLAG}, "run", False))

    def test_default_mode_in_env_is_refused(self):
        env = {ENV_CLAUDE_FLAGS: f"{PERMISSION_MODE_FLAG} {PERMISSION_MODE_DEFAULT}"}
        self.assertIsNotNone(launcher_guard.check({"launcher": LAUNCHER}, env, "run", False))

    def test_no_launcher_key_means_no_guard(self):
        self.assertIsNone(launcher_guard.check({}, {}, "run", False))

    def test_preview_run_and_status_are_not_refused(self):
        cfg = {"launcher": LAUNCHER}
        self.assertIsNone(launcher_guard.check(cfg, {}, "run", True))
        self.assertIsNone(launcher_guard.check(cfg, {}, "status", False))
        self.assertIsNone(launcher_guard.check(cfg, {}, "metrics", False))

    def test_cli_bare_run_exits_2_with_the_launcher_on_stderr(self):
        Path(self.d, "pipeline.json").write_text(json.dumps({"launcher": LAUNCHER}), encoding="utf-8")
        err = io.StringIO()
        with mock.patch.dict(os.environ), mock.patch.object(cli_wave, "run_loop", side_effect=AssertionError("loop ran")), mock.patch("sys.stderr", err):
            os.environ.pop(ENV_CLAUDE_FLAGS, None)
            rc = cli_wave.main(["run", "--stage", "s", "--dir", self.d])
        self.assertEqual(rc, 2)
        self.assertIn(LAUNCHER, err.getvalue())


if __name__ == "__main__":
    unittest.main()
