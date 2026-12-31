"""The backup paths of the claude-config sync: the install script and the sync script print the provision backup dir
before they write (a real run only), the sync script takes one UTC stamp for it, and the root rules file (.claude/CLAUDE.md)
is never pruned as stale.

install-claude-config.sh and the rsync/jq/id binaries are stubbed; HOME is a temp dir the test removes.
"""

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.support.binaries import FAKE_JQ, FAKE_RSYNC, install_fake
from tests.support.tmpdirs import tracked_mkdtemp

REPO = Path(__file__).resolve().parents[3]
SYNC_SCRIPT = REPO / "scripts" / "sync-claude-config.sh"
INSTALL_SCRIPT = REPO / "scripts" / "install-claude-config.sh"
GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
}
FAKE_INSTALL_MARKED = "echo INSTALL-RAN\nexit 0\n"
INSTALL_BACKUP_LINE = "replaced files, if any, go to "
INSTALL_SAVED_LINE = "replaced files were saved in "
SYNC_BASE_LINE = "provision backup base: "


class InstallBackupPathTest(unittest.TestCase):
    """A real install run names its backup dir before it saves the first replaced file, and that dir is the one used."""

    def setUp(self):
        root = Path(tracked_mkdtemp())
        shim_dir = root / "idshim"
        shim_dir.mkdir()
        real_id = shutil.which("id")
        if real_id is None:
            self.fail("the id binary is needed for the uid shim")
        (shim_dir / "id").write_text(f'#!/bin/sh\nif [ "$1" = -u ]; then echo 1000; else exec {shlex.quote(real_id)} "$@"; fi\n', encoding="utf-8")
        (shim_dir / "id").chmod(0o755)
        self.fakes = root / "fakes"
        self.fakes.mkdir()
        install_fake(self.fakes, "rsync", FAKE_RSYNC)
        install_fake(self.fakes, "jq", FAKE_JQ)
        patcher = mock.patch.dict(os.environ, {"PATH": f"{shim_dir}{os.pathsep}{self.fakes}{os.pathsep}{os.environ['PATH']}"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.src = root / "checkout" / ".claude"
        self.home = root / "home"
        (self.src / "tools").mkdir(parents=True)
        (self.src / "bin").mkdir()
        (self.src / "tools" / "a.py").write_text("v1\n", encoding="utf-8")
        (self.src / "bin" / "cs-x").write_text("#!/bin/sh\n", encoding="utf-8")
        (self.src / "settings.json").write_text('{"hooks": {"PreToolUse": []}}', encoding="utf-8")
        (root / "checkout" / "scripts").mkdir()
        self.script = root / "checkout" / "scripts" / "install-claude-config.sh"
        shutil.copy(INSTALL_SCRIPT, self.script)
        shutil.copy(REPO / "scripts" / "generated_agents.sh", self.script.parent)
        self.home.mkdir()
        self.dst = self.home / ".claude"

    def run_install(self):
        env = {**os.environ, "HOME": str(self.home)}
        return subprocess.run(["bash", str(self.script)], capture_output=True, text=True, check=False, timeout=60, env=env)

    def test_backup_dir_is_printed_before_the_first_replaced_file_is_saved(self):
        self.assertEqual(self.run_install().returncode, 0)
        (self.dst / "tools" / "a.py").write_text("hand edit\n", encoding="utf-8")  # differs from the checkout: replaced
        r = self.run_install()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = r.stdout.splitlines()
        announced = [i for i, line in enumerate(lines) if line.startswith(INSTALL_BACKUP_LINE)]
        saved = [i for i, line in enumerate(lines) if line.startswith(INSTALL_SAVED_LINE)]
        self.assertEqual(len(announced), 1, r.stdout)
        self.assertEqual(len(saved), 1, r.stdout)
        self.assertLess(announced[0], saved[0], r.stdout)  # the path is out before the files are copied
        backup_dir = lines[announced[0]][len(INSTALL_BACKUP_LINE) :]
        kept = list((self.dst / ".provision-backup").glob("*/tools/a.py"))
        self.assertEqual([p.read_text(encoding="utf-8") for p in kept], ["hand edit\n"])
        self.assertEqual(str(kept[0].parents[1]), backup_dir)  # the dir named is the dir the copy used
        self.assertEqual(lines[saved[0]], INSTALL_SAVED_LINE + backup_dir)

    def test_dry_run_prints_no_backup_dir_line(self):
        self.run_install()
        (self.dst / "tools" / "a.py").write_text("hand edit\n", encoding="utf-8")
        env = {**os.environ, "HOME": str(self.home)}
        r = subprocess.run(["bash", str(self.script), "--dry-run"], capture_output=True, text=True, check=False, timeout=60, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn(INSTALL_BACKUP_LINE, r.stdout)
        self.assertFalse((self.dst / ".provision-backup").exists())


class SyncRulesAndBackupTest(unittest.TestCase):
    """The sync script --apply: one provision backup base, printed before the install script runs and used by prune_stale."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "repo"
        self.home = self.tmp / "home"
        (self.repo / "scripts").mkdir(parents=True)
        (self.repo / "scripts" / "sync-claude-config.sh").write_text(SYNC_SCRIPT.read_text())
        (self.repo / "scripts" / "install-claude-config.sh").write_text(FAKE_INSTALL_MARKED)
        shutil.copy(REPO / "scripts" / "generated_agents.sh", self.repo / "scripts")
        self._git("init", "-q", "-b", "master")
        self.env = {**os.environ, **GIT_ENV, "HOME": str(self.home)}
        self.claude = self.home / ".claude"
        self.claude.mkdir(parents=True)

    def _git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.repo), "-c", "commit.gpgsign=false", *args],
            check=True,
            capture_output=True,
            text=True,
            env={**os.environ, **GIT_ENV},
        )

    def _ref_has(self, files, message):
        claude_src = self.repo / ".claude"
        shutil.rmtree(claude_src, ignore_errors=True)
        for name in files:
            path = claude_src / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"{name}\n")
        self._git("add", "-A")
        self._git("commit", "-q", "--allow-empty", "-m", message)

    def _commit_files(self, files, message):
        for name in files:
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"{name}\n")
        self._git("add", "-A")
        self._git("commit", "-q", "--allow-empty", "-m", message)

    def _manifest(self):
        return (self.claude / ".provision-manifest").read_text(encoding="utf-8").splitlines()

    def _run(self, *args):
        return subprocess.run(
            ["bash", str(self.repo / "scripts" / "sync-claude-config.sh"), *args],
            check=False,
            capture_output=True,
            text=True,
            env=self.env,
            timeout=60,
        )

    def _backups(self):
        return sorted(str(p.relative_to(self.home)) for p in (self.claude / ".provision-backup").rglob("*") if p.is_file())

    def test_apply_prints_backup_base_before_install_and_moves_stale_into_it(self):
        self._ref_has(["agents/keep.md", "old.md"], "v1")
        self.assertEqual(self._run("--apply").returncode, 0)
        for name in ["agents/keep.md", "old.md"]:
            (self.claude / name).parent.mkdir(parents=True, exist_ok=True)
            (self.claude / name).write_text(f"{name}\n")
        self._ref_has(["agents/keep.md"], "v2")
        res = self._run("--apply")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        lines = res.stdout.splitlines()
        announced = [i for i, line in enumerate(lines) if line.startswith(SYNC_BASE_LINE)]
        ran = [i for i, line in enumerate(lines) if line == "INSTALL-RAN"]
        self.assertEqual(len(announced), 1, res.stdout)
        self.assertEqual(len(ran), 1, res.stdout)
        self.assertLess(announced[0], ran[0], res.stdout)
        base = Path(lines[announced[0]][len(SYNC_BASE_LINE) :].split(" (", 1)[0])
        self.assertEqual(base.parent, self.claude / ".provision-backup")
        backups = self._backups()
        self.assertEqual(len(backups), 1, backups)
        self.assertEqual(backups[0], str((base / "old.md").relative_to(self.home)))  # same stamp as the printed base

    def test_rules_file_is_never_listed_stale_or_moved(self):
        self._ref_has(["CLAUDE.md", "agents/keep.md"], "v1")
        self.assertEqual(self._run("--apply").returncode, 0)
        (self.claude / "CLAUDE.md").write_text("rules\n")
        (self.claude / "agents" / "keep.md").parent.mkdir(parents=True, exist_ok=True)
        (self.claude / "agents" / "keep.md").write_text("keep\n")
        self._ref_has(["agents/keep.md"], "v2")  # the ref no longer has the rules file
        res = self._run("--list-stale")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(res.stdout.strip(), "none: no stale file")
        res = self._run("--apply")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual((self.claude / "CLAUDE.md").read_text(), "rules\n")
        self.assertEqual(self._backups(), [])

    def test_owner_rules_file_absent_from_ref_is_kept_and_not_listed_stale(self):
        # the owner's CLAUDE.md is not tracked: the ref has no such file, yet the manifest of an earlier sync lists it
        self._ref_has(["agents/keep.md"], "v1")
        self.claude.mkdir(parents=True, exist_ok=True)
        (self.claude / "CLAUDE.md").write_text("owner rules\n")
        (self.claude / "agents").mkdir(parents=True, exist_ok=True)
        (self.claude / "agents" / "keep.md").write_text("keep\n")
        (self.claude / ".provision-manifest").write_text("CLAUDE.md\nagents/keep.md\n", encoding="utf-8")
        res = self._run("--list-stale")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(res.stdout.strip(), "none: no stale file")
        res = self._run("--apply")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual((self.claude / "CLAUDE.md").read_text(), "owner rules\n")
        self.assertEqual(self._backups(), [])

    def test_ref_with_agent_pipeline_dir_installs_from_it(self):
        self._commit_files(["agent-pipeline/tools/x.py", "agent-pipeline/settings.json"], "v1")
        self.assertEqual(self._run("--apply").returncode, 0)
        manifest = self._manifest()
        self.assertIn("tools/x.py", manifest)
        self.assertNotIn("settings.json", manifest)  # CLAUDE_SKIP_TOP: settings.json is merged by the install step, never copied

    def test_ref_with_only_legacy_claude_dir_installs_from_it(self):
        self._commit_files(["agent-pipeline/tools/x.py", "agent-pipeline/settings.json"], "v1")
        self.assertEqual(self._run("--apply").returncode, 0)
        self.assertEqual(self._manifest(), ["tools/x.py"])

    def test_ref_with_both_dirs_installs_from_agent_pipeline_only(self):
        self._commit_files(["agent-pipeline/tools/x.py", ".claude/CLAUDE.md"], "v1")  # .claude/CLAUDE.md: post-move leftover
        self.assertEqual(self._run("--apply").returncode, 0)
        self.assertEqual(self._manifest(), ["tools/x.py"])
