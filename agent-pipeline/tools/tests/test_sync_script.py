"""scripts/sync-claude-config.sh: --apply waits for the drivers of every project, runs claude-config from a detached worktree; dry run by default, --apply writes.

install-claude-config.sh is stubbed here. The real install is covered in test_install_claude_config.py: dry run lists
would-overwrite names and leaves HOME byte-identical, and a real run keeps the old copy under .provision-backup.
"""

import contextlib
import fcntl
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.configuration import FEATURE_LOCK, INSTALL_GATE_LOCK, INSTALL_MANIFEST, INSTALL_REQUEST_LOCK, PLAN_RUN_LOCK, STAGE_LOCK

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "scripts" / "sync-claude-config.sh"
GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
}
# fakes log their arguments to $SYNC_TEST_LOG (a file outside the worktree, which the script removes)
FAKE_INSTALL = 'echo "install $*" >>"$SYNC_TEST_LOG"\n'
FAKE_INSTALL_COMPARE = (
    'echo "install $*" >>"$SYNC_TEST_LOG"\nif [ "$1" = --dry-run ]; then printf "%s\\n" "$SYNC_TEST_DRY"; else echo written >"$HOME/written.marker"; fi\n'
)
NONE_LISTING = "dry run: files that would change in HOME:\n  none: no file would be overwritten; the changes below may still apply\n"
# argv: the lock file, the gate file ("" = a driver older than the gate)
FAKE_DRIVER = """
import fcntl, sys
lock = open(sys.argv[1], "a")
fcntl.flock(lock, fcntl.LOCK_EX)
if sys.argv[2]:
    gate = open(sys.argv[2], "a")
    fcntl.flock(gate, fcntl.LOCK_SH)
print("ready", flush=True)
sys.stdin.read()
"""
# argv: the lock file, the sync script
SYNCING_DRIVER = """
import fcntl, subprocess, sys
lock = open(sys.argv[1], "a")
fcntl.flock(lock, fcntl.LOCK_EX)
sys.exit(subprocess.run(["bash", sys.argv[2], "--apply"], check=False).returncode)
"""
# argv: the sync script, the gate file, the lock files it holds besides the gate
GATED_PARENT = """
import fcntl, subprocess, sys
gate = open(sys.argv[2], "a")
fcntl.flock(gate, fcntl.LOCK_SH)
locks = [open(p, "a") for p in sys.argv[3:]]
for lock in locks:
    fcntl.flock(lock, fcntl.LOCK_EX)
sys.exit(subprocess.run(["bash", sys.argv[1], "--apply"], check=False).returncode)
"""


class SyncScriptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "repo"
        self.log = self.tmp / "calls.log"
        (self.repo / "scripts").mkdir(parents=True)
        shutil.copy(SCRIPT, self.repo / "scripts" / "sync-claude-config.sh")
        (self.repo / "scripts" / "install-claude-config.sh").write_text(FAKE_INSTALL)
        shutil.copy(REPO / "scripts" / "generated_agents.sh", self.repo / "scripts")
        self._git("init", "-q", "-b", "master")
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "fakes")
        # a scratch HOME: --apply prunes the files of the real ~/.claude/.provision-manifest that the fake ref lacks (the cs-*-guard hooks among them)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.env = {**os.environ, **GIT_ENV, "SYNC_TEST_LOG": str(self.log), "HOME": str(self.home)}

    def _git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.repo), "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, text=True, env={**os.environ, **GIT_ENV}
        )

    def _run(self, *args):
        return subprocess.run(
            ["bash", str(self.repo / "scripts" / "sync-claude-config.sh"), *args], check=False, capture_output=True, text=True, env=self.env, timeout=60
        )

    def _calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def test_model_download_runs_last_and_its_failure_keeps_the_sync(self):
        """The provisioning sees a finished sync (manifest written) and free locks, so no driver waits for a download."""
        tool = self.home / ".claude" / "tools" / "search" / "ask_env.py"
        tool.parent.mkdir(parents=True)
        tool.write_text(
            "import fcntl, os, sys\n"
            "home = os.path.join(os.environ['HOME'], '.claude')\n"
            "for name in ('.install-gate.lock', '.install-request.lock'):\n"
            "    with open(os.path.join(home, name), 'a') as f:\n"
            "        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
            "print('provision after manifest:', os.path.exists(os.path.join(home, '.provision-manifest')))\n"
            "sys.exit(1)\n",
            encoding="utf-8",
        )
        res = self._run("--apply")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("provision after manifest: True", res.stdout)
        self.assertIn("only the embedding model is missing", res.stdout)

    def test_default_run_is_dry_run_and_writes_nothing(self):
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self._calls(), ["install --dry-run"])  # install gets --dry-run
        self.assertIn("nothing written", res.stdout)
        self.assertIn("rerun with --apply to write", res.stdout)
        self.assertNotIn("restart Claude Code", res.stdout)
        worktrees = self._git("worktree", "list", "--porcelain").stdout
        self.assertEqual(worktrees.count("worktree "), 1, worktrees)  # the temp worktree is removed

    def test_apply_writes_through_install_without_dry_run(self):
        res = self._run("--apply")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self._calls(), ["install "])  # install writes: no --dry-run, no --apply
        self.assertIn("restart Claude Code", res.stdout)
        self.assertIn("synced ~/.claude from commit", res.stdout)
        worktrees = self._git("worktree", "list", "--porcelain").stdout
        self.assertEqual(worktrees.count("worktree "), 1, worktrees)  # the temp worktree is removed

    def test_apply_refused_off_master(self):
        self._git("checkout", "-q", "-b", "feature")  # HEAD is feature: --apply without --ref must refuse
        res = self._run("--apply")
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("refused", res.stdout)
        self.assertEqual(self._calls(), [])  # no install
        self.assertNotIn("restart Claude Code", res.stdout)

    def test_apply_with_ref_allowed_off_master(self):
        self._git("checkout", "-q", "-b", "feature")
        res = self._run("--apply", "--ref", "master")  # a named REF is synced from its own commit
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self._calls(), ["install "])
        self.assertIn("synced ~/.claude from commit", res.stdout)
        worktrees = self._git("worktree", "list", "--porcelain").stdout
        self.assertEqual(worktrees.count("worktree "), 1, worktrees)  # the temp worktree is removed

    def test_usage_and_unknown_flag(self):
        res = self._run("--help")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("usage: scripts/sync-claude-config.sh [--apply|--compare] [REF]", res.stdout)
        self.assertIn("dry run", res.stdout)
        res = self._run("--bogus")
        self.assertEqual(res.returncode, 2)
        self.assertEqual(self._calls(), [])

    def test_dry_run_does_not_wait_for_a_driver(self):
        self._driver(gated=False)
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self._calls(), ["install --dry-run"])

    def _driver(self, *, gated, lock="stage-a/wave.lock", home=None):
        """A fake driver of another project under this test's HOME: it holds LOCK and, when GATED, the shared gate. It ends when its stdin closes."""
        path = self.tmp / "other-project" / ".work" / lock
        path.parent.mkdir(parents=True, exist_ok=True)
        claude = self.home / ".claude"
        claude.mkdir(exist_ok=True)
        gate = str(claude / INSTALL_GATE_LOCK) if gated else ""
        env = {**self.env, "HOME": str(home or self.home)}
        proc = subprocess.Popen([sys.executable, "-I", "-c", FAKE_DRIVER, str(path), gate], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(self._end, proc)
        assert proc.stdout is not None
        self.assertEqual(proc.stdout.readline(), "ready\n")
        return proc

    def _end(self, proc):
        if proc.stdin.closed:
            return
        proc.stdin.close()
        proc.wait(timeout=30)
        proc.stdout.close()

    def _start_apply(self):
        """--apply in the background; -> (process, its first waiting line)."""
        proc = subprocess.Popen(
            ["bash", str(self.repo / "scripts" / "sync-claude-config.sh"), "--apply"],
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        assert proc.stdout is not None
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.wait, 30)
        self.addCleanup(proc.kill)
        return proc, proc.stdout.readline()

    def _request_held(self):
        with open(self.home / ".claude" / INSTALL_REQUEST_LOCK, "a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
        return False

    def test_apply_waits_for_the_end_of_another_projects_driver_without_the_gate(self):
        for lock in ("stage-a/wave.lock", "feat/phases/01-x/wave.lock", "feat/feature.lock", "plan_run.lock"):
            with self.subTest(lock=lock):
                self.log.unlink(missing_ok=True)
                driver = self._driver(gated=False, lock=lock)
                sync, line = self._start_apply()
                self.assertIn(f"pid {driver.pid} ", line)
                self.assertEqual(self._calls(), [])
                self.assertFalse(self._request_held())  # the drivers that can pause are not held up meanwhile
                self._end(driver)
                out = sync.communicate(timeout=60)[0]
                self.assertEqual(sync.returncode, 0, out)
                self.assertEqual(self._calls(), ["install "])

    def test_apply_asks_a_gated_driver_to_pause_and_writes_once_it_did(self):
        driver = self._driver(gated=True)
        sync, line = self._start_apply()
        self.assertIn("running steps", line)
        self.assertTrue(self._request_held())
        self.assertEqual(self._calls(), [])
        self._end(driver)
        out = sync.communicate(timeout=60)[0]
        self.assertEqual(sync.returncode, 0, out)
        self.assertEqual(self._calls(), ["install "])
        self.assertFalse(self._request_held())

    def test_apply_ignores_a_driver_of_another_home(self):
        self._driver(gated=False, home=self.tmp / "elsewhere")
        res = self._run("--apply")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn("waiting", res.stdout)

    def test_a_driver_syncs_itself_between_its_steps(self):
        # the driver holds its feature lock while its own child process syncs: waiting for it would never end
        lock = self.tmp / "own" / ".work" / "feat" / "feature.lock"
        lock.parent.mkdir(parents=True)
        script = str(self.repo / "scripts" / "sync-claude-config.sh")
        res = subprocess.run(
            [sys.executable, "-I", "-c", SYNCING_DRIVER, str(lock), script], env=self.env, capture_output=True, text=True, timeout=60, check=False
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertNotIn("waiting", res.stdout)

    def _sync_below(self, *locks):
        """--apply started by a process that holds the gate and LOCKS (names below a project's .work)."""
        (self.home / ".claude").mkdir(exist_ok=True)
        paths = [self.tmp / "own" / ".work" / lock for lock in locks]
        for path in paths:
            path.parent.mkdir(parents=True, exist_ok=True)
        argv = [str(self.repo / "scripts" / "sync-claude-config.sh"), str(self.home / ".claude" / INSTALL_GATE_LOCK), *map(str, paths)]
        proc = subprocess.Popen(
            [sys.executable, "-I", "-c", GATED_PARENT, *argv], env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True
        )
        assert proc.stdout is not None
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.wait, 30)
        self.addCleanup(self._kill_group, proc)
        return proc

    def _kill_group(self, proc):
        """End the parent and the sync below it: a killed parent alone would leave a waiting sync behind."""
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)

    def test_a_fixer_below_a_gate_holder_can_sync(self):
        proc = self._sync_below()
        out = proc.communicate(timeout=30)[0]
        self.assertEqual(proc.returncode, 0, out)
        self.assertEqual(self._calls(), ["install "])

    def test_two_fixers_that_sync_at_once_do_not_wait_for_each_other(self):
        procs = [self._sync_below(), self._sync_below()]
        for proc in procs:
            out = proc.communicate(timeout=30)[0]
            self.assertEqual(proc.returncode, 0, out)

    def test_a_fixer_sync_still_waits_for_another_projects_steps(self):
        driver = self._driver(gated=True)
        proc = self._sync_below()
        assert proc.stdout is not None
        self.assertIn("running steps", proc.stdout.readline())
        self.assertEqual(self._calls(), [])
        self._end(driver)
        self.assertEqual(proc.wait(timeout=30), 0)

    def test_a_step_of_a_running_driver_is_refused_at_once(self):
        for lock in ("stage-a/wave.lock", "feat/feature.lock", "plan_run.lock"):
            with self.subTest(lock=lock):
                proc = self._sync_below(lock)
                out = proc.communicate(timeout=30)[0]
                self.assertEqual(proc.returncode, 1, out)
                self.assertIn("refused: a step of a running driver", out)
                self.assertEqual(self._calls(), [])
        self.assertFalse(self._request_held())

    def test_a_long_step_ends_the_request_but_not_the_wait(self):
        self.env = {**self.env, "CLAUDE_SYNC_ASK_MAX_S": "1"}
        driver = self._driver(gated=True)
        sync, line = self._start_apply()
        self.assertIn("running steps", line)
        assert sync.stdout is not None
        self.assertIn("other projects go on", sync.stdout.readline())
        self.assertFalse(self._request_held())  # the paused drivers start again
        self.assertEqual(self._calls(), [])
        self._end(driver)
        out = sync.communicate(timeout=30)[0]
        self.assertEqual(sync.returncode, 0, out)
        self.assertEqual(self._calls(), ["install "])

    def test_apply_syncs_the_main_branch_even_when_the_checkout_moves_while_it_waits(self):
        driver = self._driver(gated=False)
        master = self._git("rev-parse", "--short", "HEAD").stdout.strip()
        sync, _line = self._start_apply()
        self._git("checkout", "-q", "-b", "feature")
        self._git("commit", "-q", "--allow-empty", "-m", "not on master")
        self._end(driver)
        out = sync.communicate(timeout=60)[0]
        self.assertEqual(sync.returncode, 0, out)
        self.assertIn(f"synced ~/.claude from commit {master}", out)

    def test_lock_names_match_the_pipeline_configuration(self):
        text = SCRIPT.read_text()
        self.assertIn(f"GATE_LOCK={INSTALL_GATE_LOCK}\n", text)
        self.assertIn(f"REQUEST_LOCK={INSTALL_REQUEST_LOCK}\n", text)
        self.assertIn(f"MANIFEST_NAME={INSTALL_MANIFEST}\n", text)
        self.assertIn(f"DRIVER_LOCKS=(/{STAGE_LOCK} /{FEATURE_LOCK} /{PLAN_RUN_LOCK})\n", text)

    def _compare_setup(self, dry_listing):
        # a fake install that writes into HOME unless it gets --dry-run: a compare that wrote would show up in HOME
        home = self.home
        (home / "settings.md").write_text("kept\n")
        self.env = {**self.env, "HOME": str(home), "SYNC_TEST_DRY": dry_listing}
        (self.repo / "scripts" / "install-claude-config.sh").write_text(FAKE_INSTALL_COMPARE)
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "compare fake")
        return home

    def _home_snapshot(self, home):
        return {str(p): p.read_bytes() for p in home.rglob("*") if p.is_file()}

    def test_compare_identical_home_exits_0_and_writes_nothing(self):
        home = self._compare_setup(NONE_LISTING)
        before = self._home_snapshot(home)
        res = self._run("--compare")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self._calls(), ["install --dry-run"])  # no write
        self.assertIn("matches commit", res.stdout)
        self.assertEqual(self._home_snapshot(home), before)

    def test_compare_differs_exits_10_and_writes_nothing(self):
        home = self._compare_setup("dry run: files that would change in HOME:\n  agents/dev.md\n")
        before = self._home_snapshot(home)
        res = self._run("--compare")
        self.assertEqual(res.returncode, 10, res.stderr)
        self.assertIn("differs", res.stdout)
        self.assertEqual(self._calls(), ["install --dry-run"])
        self.assertEqual(self._home_snapshot(home), before)

    def test_compare_runs_while_driver_lock_held(self):
        self._compare_setup(NONE_LISTING)
        lock_dir = self.repo / ".work" / "pipeline-hardening"
        lock_dir.mkdir(parents=True)
        fd = os.open(lock_dir / "wave.lock", os.O_RDWR | os.O_CREAT)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)  # --compare must not wait
        res = self._run("--compare")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self._calls(), ["install --dry-run"])


if __name__ == "__main__":
    unittest.main()
