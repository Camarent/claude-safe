import json
import os
import shlex
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.support.binaries import FAKE_JQ, FAKE_RSYNC, install_fake
from tests.support.tmpdirs import tracked_mkdtemp

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "scripts" / "install-claude-config.sh"


def snapshot(root):
    """Relative path -> bytes for every file under root (a directory tree as one comparable value)."""
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


class InstallClaudeConfigTest(unittest.TestCase):
    """The claude-config install against a scratch checkout and a scratch HOME: reruns carry updates over.

    The script refuses root (`id -u`), so setUp puts an `id` shim first on PATH that reports uid 1000 and
    delegates every other call to the real `id`. rsync and jq are fakes from support/binaries.py (install_fake), so the
    class needs only git and sh on PATH."""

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
        self.checkout = root / "checkout"
        self.src = self.checkout / ".claude"
        self.home = root / "home"
        (self.src / "tools").mkdir(parents=True)
        (self.src / "bin").mkdir()
        (self.src / "tools" / "a.py").write_text("v1\n", encoding="utf-8")
        (self.src / "bin" / "cs-x").write_text("#!/bin/sh\n", encoding="utf-8")
        (self.src / "settings.json").write_text('{"hooks": {"PreToolUse": []}}', encoding="utf-8")
        (root / "checkout" / "scripts").mkdir()
        self.script = root / "checkout" / "scripts" / "install-claude-config.sh"
        shutil.copy(SCRIPT, self.script)
        shutil.copy(REPO / "scripts" / "generated_agents.sh", self.script.parent)
        self.home.mkdir()
        self.dst = self.home / ".claude"

    def sync(self):
        env = {**os.environ, "HOME": str(self.home)}
        return subprocess.run(["bash", str(self.script)], capture_output=True, text=True, check=False, timeout=60, env=env)

    def test_the_installed_guards_block_the_call_when_they_fail(self):
        shutil.copy(REPO / "agent-pipeline" / "settings.json", self.src / "settings.json")
        self.assertIn("done claude-config", self.sync().stdout)
        installed = json.loads((self.dst / "settings.json").read_text(encoding="utf-8"))
        handlers = [hook for entry in installed["hooks"]["PreToolUse"] for hook in entry["hooks"]]
        guards = [hook for hook in handlers if "-guard" in hook["command"]]
        self.assertEqual([hook.get("onFailure") for hook in guards], ["block"] * 4)
        self.assertEqual([hook for hook in handlers if hook not in guards and "onFailure" in hook], [])

    def test_rerun_without_changes_is_skipped(self):
        self.assertIn("done claude-config", self.sync().stdout)
        self.assertIn("skip claude-config: already done", self.sync().stdout)

    def test_generated_agent_copies_move_to_the_backup_edited_ones_too(self):
        self.sync()
        nav = "Code navigation: use Grep and Glob, then Read only the slice you need. (`lp` is a container tool and is not installed on this host.)"
        copy, own = self.dst / "agents" / "pl-dev.md", self.dst / "agents" / "pl-scout.md"
        copy.parent.mkdir()
        text = f"---\nname: pl-dev\n---\n{nav}\nmy own extra rule\n"
        copy.write_text(text, encoding="utf-8")
        own.write_text("---\nname: pl-scout\n---\nmine\n", encoding="utf-8")
        env = {**os.environ, "HOME": str(self.home)}
        dry = subprocess.run(["bash", str(self.script), "--dry-run"], capture_output=True, text=True, check=False, timeout=60, env=env)
        self.assertIn("a real run moves agents/pl-dev.md to .provision-backup", dry.stdout)
        self.assertNotIn("\n  agents/", dry.stdout)  # sync --compare would read that as drift and block the driver
        self.assertTrue(copy.exists())
        out = self.sync().stdout  # no other file changed: the copy alone makes the step run
        self.assertRegex(out, r"moved agents/pl-dev\.md to \S+/\.provision-backup/\S+ \(.*your edits move with it\)")
        self.assertFalse(copy.exists())
        self.assertEqual([p.read_text(encoding="utf-8") for p in (self.dst / ".provision-backup").glob("*/agents/pl-dev.md")], [text])
        self.assertTrue(own.exists())
        self.assertIn("skip claude-config: already done", self.sync().stdout)

    def test_updated_file_reaches_the_vm_and_old_copy_is_kept(self):
        self.sync()
        (self.src / "tools" / "a.py").write_text("v2 longer\n", encoding="utf-8")
        r = self.sync()
        self.assertIn("done claude-config", r.stdout)
        self.assertEqual((self.dst / "tools" / "a.py").read_text(encoding="utf-8"), "v2 longer\n")
        saved = list((self.dst / ".provision-backup").glob("*/tools/a.py"))
        self.assertEqual([p.read_text(encoding="utf-8") for p in saved], ["v1\n"])
        self.assertIn("skip claude-config: already done", self.sync().stdout)

    def test_new_file_in_the_checkout_is_copied(self):
        self.sync()
        (self.src / "tools" / "b.py").write_text("new\n", encoding="utf-8")
        self.assertIn("done claude-config", self.sync().stdout)
        self.assertEqual((self.dst / "tools" / "b.py").read_text(encoding="utf-8"), "new\n")

    def test_agent_pipeline_dir_is_the_source_when_present(self):
        pipeline = self.checkout / "agent-pipeline"
        self.src.rename(pipeline)
        self.sync()
        self.assertEqual((self.dst / "tools" / "a.py").read_text(encoding="utf-8"), "v1\n")

    def test_claude_dir_is_the_source_without_agent_pipeline(self):
        self.sync()
        self.assertEqual((self.dst / "tools" / "a.py").read_text(encoding="utf-8"), "v1\n")

    def test_agent_pipeline_wins_when_both_dirs_exist(self):
        pipeline = self.checkout / "agent-pipeline" / "tools"
        pipeline.mkdir(parents=True)
        (pipeline / "a.py").write_text("pipeline\n", encoding="utf-8")
        self.sync()
        self.assertEqual((self.dst / "tools" / "a.py").read_text(encoding="utf-8"), "pipeline\n")

    def test_local_edit_of_a_managed_file_is_replaced_but_saved(self):
        self.sync()
        (self.dst / "tools" / "a.py").write_text("hand edit\n", encoding="utf-8")
        self.assertIn("done claude-config", self.sync().stdout)
        self.assertEqual((self.dst / "tools" / "a.py").read_text(encoding="utf-8"), "v1\n")
        saved = list((self.dst / ".provision-backup").glob("*/tools/a.py"))
        self.assertEqual([p.read_text(encoding="utf-8") for p in saved], ["hand edit\n"])

    def test_a_replaced_bin_file_is_saved_by_copy_and_never_moved_away(self):
        """rsync --backup renames the old file away before the new one lands: a cs-*-guard hook firing in that gap blocks every tool call."""
        self.sync()
        shim = self.home.parent / "shim"
        shim.mkdir()
        log = self.home.parent / "rsync-args.log"
        real = self.fakes / "rsync"
        (shim / "rsync").write_text(f'#!/bin/sh\necho "$*" >>"{log}"\nexec {real} "$@"\n', encoding="utf-8")
        (shim / "rsync").chmod(0o755)
        (self.src / "bin" / "cs-x").write_text("#!/bin/sh\n# v2\n", encoding="utf-8")
        env = {**os.environ, "HOME": str(self.home), "PATH": f"{shim}{os.pathsep}{os.environ['PATH']}"}
        r = subprocess.run(["bash", str(self.script)], capture_output=True, text=True, check=False, timeout=60, env=env)
        self.assertIn("done claude-config", r.stdout)
        self.assertEqual((self.dst / "bin" / "cs-x").read_text(encoding="utf-8"), "#!/bin/sh\n# v2\n")
        saved = list((self.dst / ".provision-backup").glob("*/bin/cs-x"))
        self.assertEqual([p.read_text(encoding="utf-8") for p in saved], ["#!/bin/sh\n"])
        self.assertNotIn("--backup", log.read_text(encoding="utf-8"))

    def test_dry_run_lists_overwrites_and_leaves_home_byte_identical(self):
        self.sync()
        (self.src / "tools" / "a.py").write_text("v2 longer\n", encoding="utf-8")
        (self.src / "tools" / "b.py").write_text("new\n", encoding="utf-8")
        before = snapshot(self.dst)
        env = {**os.environ, "HOME": str(self.home)}
        r = subprocess.run(["bash", str(self.script), "--dry-run"], capture_output=True, text=True, check=False, timeout=60, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        listed = "\n" + r.stdout + "\n"
        self.assertIn("\n  tools/a.py\n", listed)
        self.assertIn("\n  tools/b.py\n", listed)
        self.assertNotIn("tools/tools/", r.stdout)
        self.assertIn("not listed here", r.stdout)  # settings.json, ~/.local/bin, ~/.profile are named as unlisted
        self.assertEqual(snapshot(self.dst), before)
        self.assertFalse((self.dst / ".provision-backup").exists())

    def test_dry_run_dies_when_rsync_fails_instead_of_saying_up_to_date(self):
        fake = self.home.parent / "fakebin"  # a rsync that always fails, first on PATH
        fake.mkdir()
        (fake / "rsync").write_text("#!/bin/sh\necho 'rsync: boom' >&2\nexit 23\n", encoding="utf-8")
        (fake / "rsync").chmod(0o755)
        env = {**os.environ, "HOME": str(self.home), "PATH": f"{fake}{os.pathsep}{os.environ['PATH']}"}
        r = subprocess.run(["bash", str(self.script), "--dry-run"], capture_output=True, text=True, check=False, timeout=60, env=env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("rsync dry run failed", r.stderr)
        self.assertNotIn("up to date", r.stdout)
        self.assertFalse(self.dst.exists())

    def test_dry_run_with_a_missing_local_bin_link_does_not_claim_up_to_date(self):
        self.sync()  # ~/.claude is complete; removing one ~/.local/bin link makes the install step due without any file drift
        (self.home / ".local" / "bin" / "cs-x").unlink()
        env = {**os.environ, "HOME": str(self.home)}
        r = subprocess.run(["bash", str(self.script), "--dry-run"], capture_output=True, text=True, check=False, timeout=60, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("none: no file would be overwritten; the changes below may still apply", r.stdout)
        self.assertNotIn("up to date", r.stdout)

    def test_failing_rsync_on_a_populated_home_is_not_reported_as_done(self):
        self.sync()  # ~/.claude and the ~/.local/bin links are now complete: only the drift check can notice rsync
        fake = self.home.parent / "fakebin"
        fake.mkdir()
        (fake / "rsync").write_text("#!/bin/sh\necho 'rsync: boom' >&2\nexit 23\n", encoding="utf-8")
        (fake / "rsync").chmod(0o755)
        env = {**os.environ, "HOME": str(self.home), "PATH": f"{fake}{os.pathsep}{os.environ['PATH']}"}
        r = subprocess.run(["bash", str(self.script)], capture_output=True, text=True, check=False, timeout=60, env=env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("rsync dry run failed", r.stderr)
        self.assertNotIn("already done", r.stdout)

    def test_vm_only_files_stay_and_pycache_is_ignored(self):
        self.sync()
        (self.dst / "tools" / "local.py").write_text("mine\n", encoding="utf-8")
        (self.dst / "skills").mkdir()
        (self.dst / "skills" / "own.md").write_text("own\n", encoding="utf-8")
        cache = self.dst / "tools" / "__pycache__"
        cache.mkdir()
        (cache / "a.cpython-314.pyc").write_bytes(b"x")
        self.assertIn("skip claude-config: already done", self.sync().stdout)
        self.assertTrue((self.dst / "tools" / "local.py").exists())
        self.assertTrue((self.dst / "skills" / "own.md").exists())


if __name__ == "__main__":
    unittest.main()
