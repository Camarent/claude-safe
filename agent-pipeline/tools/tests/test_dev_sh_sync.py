"""scripts/dev.sh sync writes through a symlinked shared venv; lockcheck reports drift; pr-ready notes drift and never blocks.

The shell tests run a temp copy of dev.sh with a fake uv on PATH that logs its argv; everything is removed at the end."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
from pipeline import pr_base, pr_ops
from pipeline.configuration.pr_gates import LOCK_DRIFT_MSG

DEV_SH = os.path.join(os.path.dirname(os.path.dirname(TOOLS)), "scripts", "dev.sh")
# logs its argv; a `sync --frozen --dry-run` prints one change line when FAKE_UV_DRIFT is set, or fails (exit 1, not drift) when FAKE_UV_FAIL is set
FAKE_UV = (
    '#!/bin/sh\necho "$@" >> "$FAKE_UV_LOG"\n'
    'if [ "$1" = sync ] && [ "$2" = --frozen ] && [ "$3" = --dry-run ] && [ -n "$FAKE_UV_FAIL" ]; then echo "error: no network" >&2; exit 1; fi\n'
    'if [ "$1" = sync ] && [ "$2" = --frozen ] && [ "$3" = --dry-run ] && [ -n "$FAKE_UV_DRIFT" ]; then echo " ~ rich==15.0.0"; fi\n'
    "exit 0\n"
)


class DevShSyncTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()  # the temp root copy of dev.sh, the venv and the fake uv: all removed at the end
        self.addCleanup(tmp.cleanup)
        self.root = os.path.join(tmp.name, "root")
        self.bin = os.path.join(tmp.name, "bin")
        self.uv_log = os.path.join(tmp.name, "uv.log")
        self.uv_dir = os.path.join(self.root, ".uv")
        self.main_venv = os.path.join(tmp.name, "main-uv")
        os.makedirs(os.path.join(self.root, "scripts"))
        os.makedirs(self.bin)
        os.makedirs(self.main_venv)
        shutil.copy(DEV_SH, os.path.join(self.root, "scripts", "dev.sh"))
        with open(os.path.join(self.bin, "uv"), "w", encoding="utf-8") as f:
            f.write(FAKE_UV)
        os.chmod(os.path.join(self.bin, "uv"), 0o755)
        self.env = {
            **os.environ,
            "PATH": self.bin + os.pathsep + os.environ.get("PATH", ""),
            "FAKE_UV_LOG": self.uv_log,
            "DEV_UV_DIR": self.uv_dir,
        }
        self.env.pop("FAKE_UV_DRIFT", None)
        self.env.pop("FAKE_UV_FAIL", None)
        self.env.pop("UV_BIN", None)  # the gate sets UV_BIN to a real uv; dev.sh must use the fake on PATH

    def dev(self, *args, drift=False, fail=False):
        env = dict(self.env)
        if drift:
            env["FAKE_UV_DRIFT"] = "1"
        if fail:
            env["FAKE_UV_FAIL"] = "1"
        return subprocess.run(
            ["bash", os.path.join(self.root, "scripts", "dev.sh"), *args],
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )

    def uv_argv(self):
        with open(self.uv_log, encoding="utf-8") as f:
            return f.read().splitlines()

    def test_symlinked_uv_syncs_through_the_link_and_prints_target(self):
        os.symlink(self.main_venv, self.uv_dir)
        p = self.dev("sync")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(os.path.realpath(self.main_venv), p.stdout)
        self.assertIn("sync --frozen", self.uv_argv()[0])

    def test_real_uv_dir_syncs_without_target_line(self):
        os.makedirs(self.uv_dir)
        p = self.dev("sync")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn("shared venv", p.stdout)
        self.assertTrue(os.path.exists(self.uv_log))

    def test_lockcheck_exits_zero_without_drift(self):
        p = self.dev("lockcheck")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stderr, "")

    def test_lockcheck_exits_one_with_drift_message(self):
        p = self.dev("lockcheck", drift=True)
        self.assertEqual(p.returncode, 1)
        self.assertIn(LOCK_DRIFT_MSG, p.stderr)
        self.assertEqual(self.uv_argv(), ["sync --frozen --dry-run"])

    def test_lockcheck_uv_error_exits_two_not_drift(self):
        p = self.dev("lockcheck", fail=True)
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertNotIn(LOCK_DRIFT_MSG, p.stderr)
        self.assertIn("lockcheck: uv sync failed", p.stderr)


class LockDriftNoteTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()  # a fake repo with the dev script: removed at the end
        self.addCleanup(tmp.cleanup)
        self.repo = tmp.name
        os.makedirs(os.path.join(self.repo, "scripts"))
        open(os.path.join(self.repo, "scripts", "dev.sh"), "w", encoding="utf-8").close()

    def test_drift_exit_one_adds_warning(self):
        calls = []

        def runner(args, cwd):
            calls.append((args, cwd))
            return SimpleNamespace(returncode=1)

        note = pr_ops.lock_drift_note(self.repo, runner)
        self.assertEqual(note, f"; warning: {LOCK_DRIFT_MSG}")
        self.assertEqual(calls, [(["scripts/dev.sh", "lockcheck"], self.repo)])

    def test_clean_or_error_exit_adds_nothing(self):
        for code in (0, 2, 127):
            with self.subTest(code=code):
                note = pr_ops.lock_drift_note(self.repo, lambda args, cwd, c=code: SimpleNamespace(returncode=c))
                self.assertEqual(note, "")

    def test_runner_blocked_or_oserror_never_blocks_pr_ready(self):
        def timed_out(args, cwd):
            raise pr_base.BlockedError("timed out")

        def no_exec_bit(args, cwd):
            raise OSError("Permission denied")

        self.assertEqual(pr_ops.lock_drift_note(self.repo, timed_out), "")
        self.assertEqual(pr_ops.lock_drift_note(self.repo, no_exec_bit), "")

    def test_repo_without_dev_script_is_not_run(self):
        def runner(args, cwd):
            raise AssertionError("lockcheck must not run without scripts/dev.sh")

        with tempfile.TemporaryDirectory() as bare:
            self.assertEqual(pr_ops.lock_drift_note(bare, runner), "")


if __name__ == "__main__":
    unittest.main()
