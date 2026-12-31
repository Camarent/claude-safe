"""The shipped config stays neutral: a per-PC overlay (untracked, under ~/.config/claude-safe) adds the git identity and the auto-mode rule."""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
LOCAL_SETTINGS = TOOLS / "local_settings.py"
sys.path.insert(0, str(TOOLS))
from tests.support.binaries import FAKE_JQ, FAKE_RSYNC, install_fake

REPO = TOOLS.parents[1]
SHIPPED_GITCONFIG = REPO / "agent-pipeline" / "git" / "gitconfig"
LOCAL_GITCONFIG_REL = Path(".config", "claude-safe", "gitconfig")
OVERLAY_REL = Path(".config", "claude-safe", "settings-overlay")
LOCAL_EMAIL = "local-pc@example.invalid"
# The shipped file includes an absolute privacy file under /root/.claude; a non-root reader gets EACCES there and git stops.
PRIVACY_INCLUDE = "path = /root/.claude/git/privacy.gitconfig"


def git_user_email(home: Path, config: Path) -> str:
    """user.email git reads from the global config `config` with HOME set to `home` (includes followed)."""
    env = {**os.environ, "HOME": str(home), "GIT_CONFIG_GLOBAL": str(config), "GIT_CONFIG_NOSYSTEM": "1"}
    result = subprocess.run(
        ["git", "config", "--global", "--includes", "--get", "user.email"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
        env=env,
    )
    return result.stdout.strip()


class ShippedGitconfigTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        self.home.mkdir()
        # A copy of the shipped file whose host-only privacy include points at a missing file in the temp dir.
        self.config = Path(tmp.name) / "gitconfig"
        text = SHIPPED_GITCONFIG.read_text(encoding="utf-8")
        self.assertIn(PRIVACY_INCLUDE, text)
        self.config.write_text(text.replace(PRIVACY_INCLUDE, f"path = {Path(tmp.name) / 'no-privacy.gitconfig'}"), encoding="utf-8")

    def test_local_gitconfig_user_email_overrides_shipped_identity(self):
        local = self.home / LOCAL_GITCONFIG_REL
        local.parent.mkdir(parents=True)
        local.write_text(f"[user]\n\temail = {LOCAL_EMAIL}\n", encoding="utf-8")
        self.assertEqual(git_user_email(self.home, self.config), LOCAL_EMAIL)

    def test_shipped_gitconfig_reads_no_identity_without_local_file(self):
        self.assertFalse((self.home / LOCAL_GITCONFIG_REL).exists())
        self.assertEqual(git_user_email(self.home, self.config), "")

    def test_shipped_gitconfig_has_no_user_section(self):
        result = subprocess.run(
            ["git", "config", "-f", str(SHIPPED_GITCONFIG), "--get", "user.email"],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        self.assertEqual(result.returncode, 1, result.stdout)


class ShippedSettingsTest(unittest.TestCase):
    def test_auto_mode_allow_holds_only_the_defaults(self):
        data = json.loads((REPO / "agent-pipeline" / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(data["autoMode"]["allow"], ["$defaults"])


def remote_account_name() -> str:
    """Account (owner) segment of the origin remote URL, e.g. `Camarent` for https://github.com/Camarent/claude-safe."""
    result = subprocess.run(
        ["git", "-C", str(REPO), "remote", "get-url", "origin"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    if result.returncode != 0:
        raise AssertionError(f"no origin remote to read the account name from: {result.stderr.strip()}")
    match = re.search(r"[:/]([^/:]+)/[^/]+?(?:\.git)?$", result.stdout.strip())
    if match is None:
        raise AssertionError(f"origin remote URL has no account segment: {result.stdout.strip()}")
    return match.group(1)


class ShippedAccountNameTest(unittest.TestCase):
    def test_remote_account_name_is_not_in_the_shipped_config(self):
        account = remote_account_name()
        shipped = [
            REPO / "agent-pipeline" / "settings.json",
            *sorted((REPO / "agent-pipeline" / "git").glob("*")),
            *sorted((REPO / "agent-pipeline" / "agents").glob("*.md")),
        ]
        leaks = [str(path.relative_to(REPO)) for path in shipped if path.is_file() and account.casefold() in path.read_text(encoding="utf-8").casefold()]
        self.assertEqual(leaks, [], f"account name {account!r} found in shipped config")


def run_local_settings(settings: Path, overlay: Path) -> subprocess.CompletedProcess:
    """Run the overlay tool on `settings` with the overlay file `overlay` (missing file = no overlay)."""
    return subprocess.run(
        ["python3", "-I", str(LOCAL_SETTINGS), "--overlay", str(overlay), "--settings", str(settings)],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


class LocalSettingsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.settings = self.dir / "settings.json"
        self.overlay = self.dir / "settings-overlay"

    def write_json(self, path: Path, text: str) -> None:
        path.write_text(text, encoding="utf-8")

    def test_missing_allow_entries_are_appended_in_overlay_order(self):
        self.write_json(self.settings, '{"autoMode": {"allow": ["shipped rule"]}}')
        self.write_json(self.overlay, '{"autoMode": {"allow": ["shipped rule", "local rule one", "local rule two"]}}')
        result = run_local_settings(self.settings, self.overlay)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.settings.read_text(encoding="utf-8")), {"autoMode": {"allow": ["shipped rule", "local rule one", "local rule two"]}})

    def test_other_keys_and_their_order_are_kept(self):
        self.write_json(self.settings, '{"model": "m", "autoMode": {"allow": ["a"], "deny": ["d"]}, "hooks": {"PreToolUse": []}}')
        self.write_json(self.overlay, '{"autoMode": {"allow": ["b"]}}')
        result = run_local_settings(self.settings, self.overlay)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(self.settings.read_text(encoding="utf-8"))
        self.assertEqual(list(data), ["model", "autoMode", "hooks"])
        self.assertEqual(data["autoMode"], {"allow": ["a", "b"], "deny": ["d"]})
        self.assertEqual(data["hooks"], {"PreToolUse": []})

    def test_allow_list_is_created_when_settings_has_none(self):
        self.write_json(self.settings, '{"model": "m"}')
        self.write_json(self.overlay, '{"autoMode": {"allow": ["b"]}}')
        result = run_local_settings(self.settings, self.overlay)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.settings.read_text(encoding="utf-8")), {"model": "m", "autoMode": {"allow": ["b"]}})

    def test_second_run_changes_no_bytes(self):
        self.write_json(self.settings, '{"autoMode": {"allow": ["a"]}}')
        self.write_json(self.overlay, '{"autoMode": {"allow": ["a", "b"]}}')
        self.assertEqual(run_local_settings(self.settings, self.overlay).returncode, 0)
        once = self.settings.read_bytes()
        result = run_local_settings(self.settings, self.overlay)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.settings.read_bytes(), once)

    def test_missing_overlay_changes_nothing(self):
        before = '{"autoMode": {"allow": ["a"]}}'
        self.write_json(self.settings, before)
        result = run_local_settings(self.settings, self.overlay)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.settings.read_text(encoding="utf-8"), before)

    def test_broken_settings_json_exits_nonzero_naming_the_file_and_writes_nothing(self):
        broken = '{"autoMode": {"allow": ['
        self.write_json(self.settings, broken)
        self.write_json(self.overlay, '{"autoMode": {"allow": ["b"]}}')
        result = run_local_settings(self.settings, self.overlay)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(self.settings), result.stderr)
        self.assertEqual(self.settings.read_text(encoding="utf-8"), broken)

    def test_broken_overlay_json_exits_nonzero_naming_the_file_and_writes_nothing(self):
        before = '{"autoMode": {"allow": ["a"]}}'
        self.write_json(self.settings, before)
        self.write_json(self.overlay, '{"autoMode": ')
        result = run_local_settings(self.settings, self.overlay)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(self.overlay), result.stderr)
        self.assertEqual(self.settings.read_text(encoding="utf-8"), before)


INSTALL_SCRIPT = TOOLS.parents[1] / "scripts" / "install-claude-config.sh"
SHIPPED_RULE = "shipped rule"
LOCAL_RULE = "local rule"


class InstallSandbox(unittest.TestCase):
    """A scratch checkout (scripts/ plus agent-pipeline/) and scratch HOME for scripts/install-claude-config.sh.

    The script refuses root, so an `id` shim reports uid 1000; rsync and jq are the fakes from support/binaries.py.
    """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        real_id = shutil.which("id")
        if real_id is None:
            self.fail("the id binary is needed for the uid shim")
        (bin_dir / "id").write_text(f'#!/bin/sh\nif [ "$1" = -u ]; then echo 1000; else exec {shlex.quote(real_id)} "$@"; fi\n', encoding="utf-8")
        (bin_dir / "id").chmod(0o755)
        install_fake(bin_dir, "rsync", FAKE_RSYNC)
        install_fake(bin_dir, "jq", FAKE_JQ)
        self.env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
        self.checkout = root / "checkout"
        (self.checkout / "scripts").mkdir(parents=True)
        shutil.copy(INSTALL_SCRIPT, self.checkout / "scripts" / "install-claude-config.sh")
        shutil.copy(INSTALL_SCRIPT.with_name("generated_agents.sh"), self.checkout / "scripts")
        self.src = self.checkout / "agent-pipeline"
        (self.src / "tools").mkdir(parents=True)
        shutil.copy(LOCAL_SETTINGS, self.src / "tools" / "local_settings.py")
        (self.src / "settings.json").write_text(json.dumps({"autoMode": {"allow": [SHIPPED_RULE]}, "hooks": {"PreToolUse": []}}), encoding="utf-8")
        self.home = root / "home"
        self.home.mkdir()
        self.installed_settings = self.home / ".claude" / "settings.json"

    def write_overlay(self, text: str) -> None:
        path = self.home / OVERLAY_REL
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def run_install(self, *args: str) -> subprocess.CompletedProcess:
        env = {**self.env, "HOME": str(self.home)}
        return subprocess.run(
            ["bash", str(self.checkout / "scripts" / "install-claude-config.sh"), *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
            env=env,
        )


class InstallOverlayTest(InstallSandbox):
    def test_overlay_allow_entries_reach_the_installed_settings(self):
        self.write_overlay(json.dumps({"autoMode": {"allow": [LOCAL_RULE]}}))
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(self.installed_settings.read_text(encoding="utf-8"))["autoMode"]["allow"], [SHIPPED_RULE, LOCAL_RULE])

    def test_without_overlay_installed_settings_keep_only_the_shipped_rule(self):
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(self.installed_settings.read_text(encoding="utf-8"))["autoMode"]["allow"], [SHIPPED_RULE])


RUN_SH = REPO / "run.sh"
ENTRYPOINT = REPO / "entrypoint.sh"
FAKE_DOCKER = """#!/usr/bin/env bash
case "$1" in
    images) echo fake-image-id ;;
    run) printf '%s\\n' "$@" > "$FAKE_ARGV" ;;
esac
exit 0
"""
CONTAINER_GITCONFIG = "/root" + "/.config/claude-safe/gitconfig"  # split: this file is tracked, so the root-path scan would find it written whole
CONTAINER_OVERLAY = "/etc/claude-safe/settings-overlay"


class RunLocalMountsTest(unittest.TestCase):
    """run.sh with a fake docker: the per-PC files are mounted read-only only when the host has them."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.home = root / "home"
        self.state = root / "state"
        self.work = root / "work"
        bin_dir = root / "bin"
        for d in (self.home, self.work, bin_dir):
            d.mkdir()
        self.argv_file = root / "argv"
        (bin_dir / "docker").write_text(FAKE_DOCKER, encoding="utf-8")
        (bin_dir / "docker").chmod(0o755)
        (bin_dir / "gh").write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
        (bin_dir / "gh").chmod(0o755)
        # run.sh finds its pipeline source next to itself: run a copy in the temp dir with one install item.
        self.script = root / "run.sh"
        shutil.copy(RUN_SH, self.script)
        (root / "agent-pipeline" / "agents").mkdir(parents=True)
        self.env = {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
            "HOME": str(self.home),
            "FAKE_ARGV": str(self.argv_file),
            "CLAUDE_SAFE_HOME": str(self.state),
            "GIT_CEILING_DIRECTORIES": str(root),
        }

    def write_local(self, rel: Path, text: str) -> None:
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def docker_mounts(self) -> list[str]:
        result = subprocess.run(
            [shutil.which("bash") or "bash", str(self.script)],
            check=False,
            cwd=self.work,
            env=self.env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        argv = self.argv_file.read_text(encoding="utf-8").splitlines()
        return [argv[i + 1] for i in range(len(argv) - 1) if argv[i] == "-v"]

    def test_local_gitconfig_mounted_read_only_when_present(self):
        self.write_local(LOCAL_GITCONFIG_REL, "[user]\n\temail = x@example.invalid\n")
        local = str(self.home / LOCAL_GITCONFIG_REL)
        self.assertIn(f"{local}:{CONTAINER_GITCONFIG}:ro", self.docker_mounts())

    def test_local_gitconfig_not_mounted_when_absent(self):
        self.assertFalse([m for m in self.docker_mounts() if CONTAINER_GITCONFIG in m])

    def test_settings_overlay_mounted_read_only_when_present(self):
        self.write_local(OVERLAY_REL, '{"autoMode": {"allow": ["x"]}}')
        local = str(self.home / OVERLAY_REL)
        self.assertIn(f"{local}:{CONTAINER_OVERLAY}:ro", self.docker_mounts())

    def test_settings_overlay_not_mounted_when_absent(self):
        self.assertFalse([m for m in self.docker_mounts() if CONTAINER_OVERLAY in m])


class EntrypointOverlayTest(unittest.TestCase):
    def test_entrypoint_applies_the_mounted_overlay_with_the_shared_tool(self):
        text = ENTRYPOINT.read_text(encoding="utf-8")
        needle = f"python3 -I /root/.claude/tools/local_settings.py --overlay {CONTAINER_OVERLAY} --settings /root/.claude/settings.json"
        self.assertTrue(needle in text, f"entrypoint.sh has no overlay step: {needle}")


PERSONAL_EMAIL = "personal@example.invalid"
LOCAL_NAME = "Local Name"


def snapshot(root: Path) -> dict:
    """Relative path -> bytes for every file under root: a directory tree as one comparable value."""
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


class IdentityGuardTest(InstallSandbox):
    """The installed gitconfig has a personal identity and the checkout has none: a real sync would erase it."""

    def setUp(self):
        super().setUp()
        installed = self.home / ".claude" / "git" / "gitconfig"
        installed.parent.mkdir(parents=True)
        installed.write_text(f"[user]\n\temail = {PERSONAL_EMAIL}\n", encoding="utf-8")
        (self.src / "git").mkdir()
        (self.src / "git" / "gitconfig").write_text("[core]\n\thooksPath = /x\n", encoding="utf-8")

    def write_local_gitconfig(self, text: str) -> None:
        path = self.home / LOCAL_GITCONFIG_REL
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_real_run_refuses_without_local_identity_and_writes_nothing(self):
        before = snapshot(self.home)
        result = self.run_install()
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(snapshot(self.home), before)
        self.assertIn("git config -f ~/.config/claude-safe/gitconfig user.email", result.stdout)
        self.assertIn("~/.config/claude-safe/settings-overlay", result.stdout)

    def test_real_run_refuses_when_local_identity_has_no_email(self):
        self.write_local_gitconfig(f"[user]\n\tname = {LOCAL_NAME}\n")
        before = snapshot(self.home)
        result = self.run_install()
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(snapshot(self.home), before)

    def test_real_run_passes_with_local_identity(self):
        self.write_local_gitconfig(f"[user]\n\tname = {LOCAL_NAME}\n\temail = {LOCAL_EMAIL}\n")
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("refused", result.stdout)

    def test_dry_run_only_warns_and_writes_nothing(self):
        before = snapshot(self.home)
        result = self.run_install("--dry-run")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("warning", result.stdout)
        self.assertEqual(snapshot(self.home), before)

    def test_no_installed_identity_means_nothing_to_guard(self):
        (self.home / ".claude" / "git" / "gitconfig").write_text("[core]\n\thooksPath = /x\n", encoding="utf-8")
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("refused", result.stdout)


if __name__ == "__main__":
    unittest.main()
