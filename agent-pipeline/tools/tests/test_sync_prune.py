"""scripts/sync-claude-config.sh prunes the ~/.claude files the ref no longer has: listed by the dry run, moved (not deleted)
into .provision-backup by --apply, reported by --list-stale. Files outside the sync manifest (user files) are never touched;
the one exception is the generated agents/pl-<role>.md copies of older versions, known by their text.

install-claude-config.sh is stubbed; HOME is a temp dir that the test removes.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import PIPELINE_PROJECT_FILE
from tests.support.gitrepo import fresh_repo

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "scripts" / "sync-claude-config.sh"
GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
}
FAKE_INSTALL = "exit 0\n"


class SyncPruneTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "repo"
        self.home = self.tmp / "home"
        fresh_repo(str(self.repo), "master")
        (self.repo / "scripts").mkdir(parents=True)
        (self.repo / "scripts" / "sync-claude-config.sh").write_text(SCRIPT.read_text())
        (self.repo / "scripts" / "install-claude-config.sh").write_text(FAKE_INSTALL)
        shutil.copy(REPO / "scripts" / "generated_agents.sh", self.repo / "scripts")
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
        # replace the checkout's .claude/ with exactly these files and commit it
        claude_src = self.repo / ".claude"
        shutil.rmtree(claude_src, ignore_errors=True)
        for name in files:
            path = claude_src / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"{name}\n")
        self._git("add", "-A")
        self._git("commit", "-q", "--allow-empty", "-m", message)

    def _run(self, *args):
        return subprocess.run(
            ["bash", str(self.repo / "scripts" / "sync-claude-config.sh"), *args],
            check=False,
            capture_output=True,
            text=True,
            env=self.env,
            timeout=60,
        )

    def _home_files(self):
        return sorted(str(p.relative_to(self.home)) for p in self.home.rglob("*") if p.is_file())

    def _backups(self):
        return sorted(str(p.relative_to(self.home)) for p in (self.claude / ".provision-backup").rglob("*") if p.is_file())

    def test_apply_names_the_main_checkout_for_the_pipeline_backlog(self):
        self._ref_has(["agents/keep.md"], "v1")
        self.assertFalse((self.claude / PIPELINE_PROJECT_FILE).exists())
        res = self._run("--apply")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual((self.claude / PIPELINE_PROJECT_FILE).read_text(encoding="utf-8"), f"{self.repo.resolve()}\n")

    def _install_v1_then_remove_old(self):
        # v1 ships agents/keep.md and old.md; apply records them in the manifest, then v2 drops old.md from the ref.
        self._ref_has(["agents/keep.md", "old.md"], "v1")
        res = self._run("--apply")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        for name in ["agents/keep.md", "old.md"]:
            (self.claude / name).parent.mkdir(parents=True, exist_ok=True)
            (self.claude / name).write_text(f"{name}\n")
        self._ref_has(["agents/keep.md"], "v2")

    def test_dry_run_lists_stale_and_writes_nothing(self):
        self._install_v1_then_remove_old()
        before = self._home_files()
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("  old.md", res.stdout)
        self.assertIn("nothing written", res.stdout)
        self.assertEqual(self._home_files(), before)  # nothing moved, no backup folder
        self.assertTrue((self.claude / "old.md").exists())

    def test_a_ref_without_claude_files_prunes_nothing(self):
        """A ref with no .claude files made every manifest file look stale, the cs-*-guard hooks among them (a fake-repo test did this to the real ~/.claude)."""
        self._install_v1_then_remove_old()
        self._ref_has([], "no pipeline here")
        res = self._run("--apply")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertTrue((self.claude / "old.md").exists())
        self.assertTrue((self.claude / "agents" / "keep.md").exists())
        self.assertFalse((self.claude / ".provision-backup").exists())

    def test_apply_moves_stale_into_backup_not_deleted(self):
        self._install_v1_then_remove_old()
        res = self._run("--apply")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertFalse((self.claude / "old.md").exists())
        backups = self._backups()
        self.assertEqual(len(backups), 1, backups)
        self.assertTrue(backups[0].endswith("/old.md"), backups)
        kept = self.home / backups[0]
        self.assertEqual(kept.read_text(), "old.md\n")  # moved, content intact
        self.assertTrue((self.claude / "agents" / "keep.md").exists())

    def test_user_files_never_listed_or_removed(self):
        self._install_v1_then_remove_old()
        user_file = self.claude / "mine.md"  # user-added, never in any ref
        user_file.write_text("mine\n")
        res = self._run("--list-stale")
        self.assertNotIn("mine.md", res.stdout)
        res = self._run("--apply")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertTrue(user_file.exists())
        self.assertEqual([p for p in self._backups() if "mine" in p], [])

    def _agent_copies(self):
        # -> (generated, own): the copies an older version wrote, and the user's own files whose names start the same way
        nav = "Code navigation: use Grep and Glob, then Read only the slice you need. (`lp` is a container tool and is not installed on this host.)"
        fixer = "description: Clears a paused pipeline driver. Runs once when the driver exits blocked (exit 4) with open asks; reads the block"
        generated = {
            "pl-dev.md": f"---\nname: pl-dev\ndescription: Developer\n---\n\n{nav}\nrules\n",
            "pl-fixer.md": f"---\nname: pl-fixer\n{fixer}\n---\n\nrules\n",
        }
        own = {
            "pl-scout.md": "---\nname: pl-scout\ndescription: my own scout\n---\nmine\n",  # a role name, another text
            "pl-mine.md": f"---\nname: pl-mine\n---\n{nav}\n",  # made from a copy, under a name the generator never used
            "pl-tester.md": f"---\nname: my-tester\n---\n{nav}\n",  # renamed inside
            "pl-ops.md": f"---\nname: pl-ops\n---\nI removed this line: {nav}\n",  # quotes the line
        }
        agents = self.claude / "agents"
        agents.mkdir(parents=True, exist_ok=True)
        for name, text in {**generated, **own}.items():
            (agents / name).write_text(text)
        target = self.tmp / "pl-merger.md"  # a user's link to a file kept elsewhere
        target.write_text(f"---\nname: pl-merger\n---\n{nav}\n")
        (agents / "pl-merger.md").unlink(missing_ok=True)
        (agents / "pl-merger.md").symlink_to(target)
        return generated, own

    def test_generated_agent_copies_are_moved_and_own_pl_files_stay(self):
        for first_sync in (True, False):  # without a manifest, then with one
            with self.subTest(first_sync=first_sync):
                self._ref_has(["agents/keep.md"], "ref")
                self.assertEqual((self.claude / ".provision-manifest").exists(), not first_sync)
                generated, own = self._agent_copies()
                listed = [f"agents/{name}" for name in generated]
                before = self._home_files()
                res = self._run("--list-stale")
                self.assertEqual((res.returncode, res.stdout.split()), (10, listed), res.stderr)
                res = self._run()
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertEqual([ln.strip() for ln in res.stdout.splitlines() if ln.startswith("  agents/pl-")], listed)
                self.assertIn("your edits move with it", res.stdout)
                self.assertEqual(self._home_files(), before)
                res = self._run("--apply")
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                self.assertRegex(res.stdout, r"pruned agents/pl-dev\.md \(.*your edits move with it; kept in \S+/\.provision-backup/")
                for name, text in generated.items():
                    self.assertFalse((self.claude / "agents" / name).exists(), name)
                    kept = [p for p in self._backups() if p.endswith(f"/agents/{name}")]
                    self.assertEqual([(self.home / p).read_text() for p in kept], [text], name)
                for name, text in own.items():
                    self.assertEqual((self.claude / "agents" / name).read_text(), text)
                self.assertTrue((self.claude / "agents" / "pl-merger.md").is_symlink())
                self.assertEqual(self._run("--list-stale").returncode, 0)
                shutil.rmtree(self.claude / ".provision-backup")

    def test_a_ref_without_claude_files_keeps_the_generated_copies(self):
        self._ref_has([], "no pipeline here")
        self._agent_copies()
        self.assertEqual(self._run("--list-stale").returncode, 0)
        self.assertEqual(self._run("--apply").returncode, 0)
        self.assertTrue((self.claude / "agents" / "pl-dev.md").exists())

    def test_first_sync_without_manifest_prunes_nothing(self):
        self._ref_has(["agents/keep.md"], "v1")
        (self.claude / "old.md").write_text("old\n")  # on the VM, no manifest yet
        res = self._run("--apply")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertTrue((self.claude / "old.md").exists())

    def _bin_links(self):
        # the ref ships bin/live.sh only; ~/.claude/bin holds live.sh and old.sh (not in the ref)
        self._ref_has(["bin/live.sh", "agents/keep.md"], "v1")
        bin_dir = self.claude / "bin"
        bin_dir.mkdir(parents=True)
        (bin_dir / "live.sh").write_text("live\n")
        (bin_dir / "old.sh").write_text("old\n")
        local = self.home / ".local" / "bin"
        local.mkdir(parents=True)
        (local / "live").symlink_to(bin_dir / "live.sh")  # live pipeline link
        (local / "old").symlink_to(bin_dir / "old.sh")  # target exists, the ref no longer ships it
        (local / "gone").symlink_to(bin_dir / "gone.sh")  # target missing
        (local / "elsewhere").symlink_to(self.tmp / "elsewhere.sh")  # dangling, outside ~/.claude/bin
        other = self.tmp / "other.sh"
        other.write_text("other\n")
        (local / "other").symlink_to(other)  # live, outside ~/.claude/bin
        (local / "tool").write_text("regular file\n")
        self.local = local
        self.bin_dir = bin_dir

    def test_dry_run_names_stale_bin_links_and_writes_nothing(self):
        self._bin_links()
        before = self._home_files()
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(f"  {self.local / 'old'}", res.stdout)
        self.assertIn(f"  {self.local / 'gone'}", res.stdout)
        self.assertNotIn(f"  {self.local / 'live'}", res.stdout)
        self.assertNotIn(f"  {self.local / 'elsewhere'}", res.stdout)
        self.assertNotIn(f"  {self.local / 'other'}", res.stdout)
        self.assertEqual(self._home_files(), before)
        self.assertTrue((self.local / "gone").is_symlink())

    def test_list_stale_names_only_stale_bin_links(self):
        self._bin_links()
        res = self._run("--list-stale")
        self.assertEqual(res.returncode, 10, res.stdout + res.stderr)
        self.assertEqual(
            set(res.stdout.strip().split("\n")),
            {str(self.local / "gone"), str(self.local / "old")},
        )

    def test_apply_removes_exactly_the_stale_bin_links(self):
        self._bin_links()
        res = self._run("--apply")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertFalse((self.local / "gone").is_symlink())
        self.assertFalse((self.local / "old").is_symlink())
        self.assertTrue((self.local / "live").is_symlink())
        self.assertTrue((self.local / "live").exists())
        self.assertTrue((self.local / "elsewhere").is_symlink())
        self.assertTrue((self.local / "other").is_symlink())
        self.assertTrue((self.local / "tool").is_file())
        self.assertTrue((self.bin_dir / "old.sh").exists())  # the link is removed, its target is not

    def test_list_stale_exit_codes(self):
        self._install_v1_then_remove_old()
        res = self._run("--list-stale")
        self.assertEqual(res.returncode, 10, res.stdout + res.stderr)
        self.assertEqual(res.stdout.strip(), "old.md")
        self.assertTrue((self.claude / "old.md").exists())
        res = self._run("--apply")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        res = self._run("--list-stale")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("none: no stale file", res.stdout)
