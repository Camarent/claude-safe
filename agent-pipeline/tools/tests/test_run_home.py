"""run.sh keeps the container home in a host state dir; the checkout only feeds read-only pipeline items."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.dirname(TOOLS))
RUN_SH = os.path.join(ROOT, "run.sh")
ENTRYPOINT = os.path.join(ROOT, "entrypoint.sh")
# Install items that root start-up runs from: the xtools script, its tool folder, its apt table.
ROOT_TOOL_ITEMS = ("tools", "bin", "EXTRA-TOOLS.md")
CREDENTIALS = ".credentials.json"
SETTINGS = "settings.json"
TEMPLATE = '{"hooks": {"PreToolUse": [{"command": "cs-cmd-guard"}]}}\n'

# Fake docker: `info` and `images` succeed (the image counts as built), `ps` prints nothing,
# `run` records its argv and exits 0.
FAKE_DOCKER = """#!/usr/bin/env bash
case "$1" in
    images) echo fake-image-id ;;
    run) printf '%s\\n' "$@" > "$FAKE_ARGV" ;;
esac
exit 0
"""


class RunHomeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.join(self.tmp.name, "home")
        self.state = os.path.join(self.tmp.name, "state")
        self.bin = os.path.join(self.tmp.name, "bin")
        self.work = os.path.join(self.tmp.name, "work")
        for d in (self.home, self.bin, self.work):
            os.makedirs(d)
        # run.sh resolves its pipeline source from its own dir: run a copy in the temp dir
        # with a pipeline source dir holding one item.
        self.script = os.path.join(self.tmp.name, "run.sh")
        shutil.copy(RUN_SH, self.script)
        self.pipeline = os.path.join(self.tmp.name, ".claude")
        os.makedirs(os.path.join(self.pipeline, "agents"))
        # run.sh mounts the install items from the agent-pipeline dir; self.pipeline stays the legacy dir for the migration tests.
        self.source = os.path.join(self.tmp.name, "agent-pipeline")
        os.makedirs(os.path.join(self.source, "agents"))
        self.argv_file = os.path.join(self.tmp.name, "argv")
        fake = os.path.join(self.bin, "docker")
        with open(fake, "w", encoding="utf-8") as f:
            f.write(FAKE_DOCKER)
        os.chmod(fake, 0o755)
        fake_gh = os.path.join(self.bin, "gh")
        with open(fake_gh, "w", encoding="utf-8") as f:
            f.write("#!/usr/bin/env bash\nexit 1\n")
        os.chmod(fake_gh, 0o755)

    def run_result(self):
        """Run the copied run.sh with the fake docker; returns the CompletedProcess."""
        env = {
            "PATH": self.bin + os.pathsep + os.environ.get("PATH", ""),
            "HOME": self.home,
            "FAKE_ARGV": self.argv_file,
            "CLAUDE_SAFE_HOME": self.state,
            # Keep git from finding the repo above the temp dir: the pipeline source is then untracked.
            "GIT_CEILING_DIRECTORIES": os.path.dirname(self.tmp.name),
        }
        return subprocess.run(
            [shutil.which("bash") or "bash", self.script],
            check=False,
            cwd=self.work,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def run_script(self):
        """Run the copied run.sh with the fake docker; returns the docker argv."""
        result = self.run_result()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with open(self.argv_file, encoding="utf-8") as f:
            return f.read().splitlines()

    def legacy_dirs(self):
        base = os.path.join(self.home, ".config", "claude-safe")
        if not os.path.isdir(base):
            return []
        return [os.path.join(base, n) for n in os.listdir(base) if n.startswith("legacy-home-")]

    def seed_legacy(self):
        """Untracked legacy state in the pipeline source dir; CLAUDE.md is an install item (tracked fallback)."""
        files = {
            ".credentials.json": '{"token": "old"}',
            ".claude.json": '{"theme": "light"}',
            "settings.json": '{"model": "x"}',
            "CLAUDE.md": "# rules\n",
            os.path.join("backups", "old.json"): '{"theme": "dark"}',
        }
        for rel, content in files.items():
            path = os.path.join(self.pipeline, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
        return files

    def read(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def legacy_copy(self, rel):
        """Where a legacy file is now: the state dir or the legacy dir."""
        for root in [self.state, *self.legacy_dirs()]:
            for candidate in (os.path.join(root, ".claude", rel), os.path.join(root, rel)):
                if os.path.exists(candidate):
                    return candidate
        return None

    @staticmethod
    def mounts(argv):
        """Every `-v SRC:DST[:OPTS]` value in docker argv, in order."""
        return [argv[i + 1] for i in range(len(argv) - 1) if argv[i] == "-v"]

    def test_run_sh_has_no_claude_docker_dir(self):
        with open(RUN_SH, encoding="utf-8") as f:
            self.assertNotIn("claudeDockerDir", f.read())

    def test_state_dir_mounted_as_home_and_pipeline_item_read_only(self):
        argv = self.run_script()
        mounts = self.mounts(argv)
        self.assertIn(f"{self.state}:/root", mounts)
        self.assertIn(f"{self.source}/agents:/root/.claude/agents:ro", mounts)

    def test_checkout_is_never_mounted_as_home(self):
        argv = self.run_script()
        for m in self.mounts(argv):
            src, _, dst = m.partition(":")
            self.assertFalse(dst == "/root" and src != self.state, m)
            self.assertFalse(src == self.tmp.name and dst.startswith("/root"), m)

    def test_missing_install_item_is_skipped(self):
        argv = self.run_script()
        for m in self.mounts(argv):
            self.assertNotIn("/root/.claude/tools", m)

    def test_no_backup_seeds_empty_home_json_in_state_dir(self):
        self.run_script()
        with open(os.path.join(self.state, ".claude.json"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "{}\n")

    def test_home_json_restored_from_state_dir_backup(self):
        backups = os.path.join(self.state, ".claude", "backups")
        os.makedirs(backups)
        with open(os.path.join(backups, "old.json"), "w", encoding="utf-8") as f:
            f.write('{"theme": "dark"}')
        self.run_script()
        with open(os.path.join(self.state, ".claude.json"), encoding="utf-8") as f:
            self.assertEqual(f.read(), '{"theme": "dark"}')

    def test_no_credentials_written_into_checkout_or_work_dir(self):
        self.run_script()
        for root in (self.pipeline, self.work, self.tmp.name):
            for dirpath, _, filenames in os.walk(root):
                if dirpath.startswith(self.state):
                    continue
                self.assertNotIn(CREDENTIALS, filenames, dirpath)

    def test_second_run_reuses_credentials_in_state_dir(self):
        creds_dir = os.path.join(self.state, ".claude")
        os.makedirs(creds_dir)
        creds = os.path.join(creds_dir, CREDENTIALS)
        with open(creds, "w", encoding="utf-8") as f:
            f.write("{}")
        argv = self.run_script()
        self.assertIn(f"{self.state}:/root", self.mounts(argv))
        self.assertTrue(os.path.isfile(creds))
        with open(creds, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{}")

    def test_migration_twice_leaves_one_copy(self):
        self.seed_legacy()
        self.run_script()
        self.run_script()
        creds = os.path.join(self.state, ".claude", CREDENTIALS)
        self.assertEqual(self.read(creds), '{"token": "old"}')
        self.assertEqual(len(self.legacy_dirs()), 1)
        self.assertTrue(os.path.isfile(os.path.join(self.state, ".migrated-from-repo")))

    def template_settings(self):
        """Write the settings.json template into the pipeline source dir; returns its path."""
        path = os.path.join(self.source, SETTINGS)
        with open(path, "w", encoding="utf-8") as f:
            f.write(TEMPLATE)
        return path

    def test_empty_state_dir_gets_template_settings(self):
        self.template_settings()
        self.run_script()
        self.assertEqual(self.read(os.path.join(self.state, ".claude", SETTINGS)), TEMPLATE)

    def test_state_settings_without_guard_stays_unchanged_and_warns(self):
        template = self.template_settings()
        target = os.path.join(self.state, ".claude", SETTINGS)
        os.makedirs(os.path.dirname(target))
        with open(target, "w", encoding="utf-8") as f:
            f.write('{"model": "mine"}')
        result = self.run_result()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.read(target), '{"model": "mine"}')
        self.assertIn(target, result.stderr)
        self.assertIn(template, result.stderr)

    def test_legacy_settings_wins_over_template(self):
        self.template_settings()
        self.seed_legacy()
        self.run_script()
        self.assertEqual(self.read(os.path.join(self.state, ".claude", SETTINGS)), '{"model": "x"}')

    def test_missing_template_warns_and_run_goes_on(self):
        result = self.run_result()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(SETTINGS, result.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.state, ".claude", SETTINGS)))

    def test_dockerfile_cs_wrapper_comment_names_container_path(self):
        with open(os.path.join(ROOT, "Dockerfile"), encoding="utf-8") as f:
            lines = [line for line in f if "cs-* wrappers" in line]
        self.assertEqual(len(lines), 1)
        self.assertIn("~/.claude/bin", lines[0])
        self.assertNotIn("agent-pipeline", lines[0])

    def test_migration_does_not_overwrite_state_credentials(self):
        creds_dir = os.path.join(self.state, ".claude")
        os.makedirs(creds_dir)
        with open(os.path.join(creds_dir, CREDENTIALS), "w", encoding="utf-8") as f:
            f.write('{"token": "new"}')
        self.seed_legacy()
        self.run_script()
        self.assertEqual(self.read(os.path.join(creds_dir, CREDENTIALS)), '{"token": "new"}')
        (legacy,) = self.legacy_dirs()
        self.assertEqual(self.read(os.path.join(legacy, CREDENTIALS)), '{"token": "old"}')

    def test_legacy_dir_holds_moved_items_and_source_has_none(self):
        self.seed_legacy()
        self.run_script()
        (legacy,) = self.legacy_dirs()
        for name in (CREDENTIALS, ".claude.json", os.path.join("backups", "old.json")):
            self.assertTrue(os.path.isfile(os.path.join(legacy, name)), name)
            self.assertFalse(os.path.exists(os.path.join(self.pipeline, name)), name)
        self.assertFalse(os.path.exists(os.path.join(self.pipeline, "settings.json")))
        self.assertFalse(os.path.exists(os.path.join(self.pipeline, CREDENTIALS)))

    def test_migration_deletes_nothing(self):
        files = self.seed_legacy()
        self.run_script()
        for rel, content in files.items():
            copy = self.legacy_copy(rel)
            self.assertIsNotNone(copy, rel)
            self.assertEqual(self.read(copy), content, rel)

    def test_failed_move_leaves_no_marker(self):
        self.seed_legacy()
        # A file where the legacy parent dir belongs: the legacy dir cannot be created.
        os.makedirs(os.path.join(self.home, ".config"))
        with open(os.path.join(self.home, ".config", "claude-safe"), "w", encoding="utf-8") as f:
            f.write("blocker")
        result = self.run_result()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.state, ".migrated-from-repo")))
        self.assertTrue(os.path.isfile(os.path.join(self.pipeline, CREDENTIALS)))

    def test_credentials_reappearing_after_marker_warns_and_changes_nothing(self):
        self.seed_legacy()
        self.run_script()
        self.seed_legacy()
        result = self.run_result()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(CREDENTIALS, result.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.pipeline, CREDENTIALS)))
        self.assertEqual(len(self.legacy_dirs()), 1)

    def test_git_tracked_settings_stay_in_source_and_are_copied(self):
        subprocess.run(["git", "init", "-q", self.tmp.name], check=True)
        self.seed_legacy()
        subprocess.run(["git", "-C", self.tmp.name, "add", os.path.join(".claude", "settings.json")], check=True)
        self.run_script()
        self.assertTrue(os.path.isfile(os.path.join(self.pipeline, "settings.json")))
        self.assertEqual(self.read(os.path.join(self.state, ".claude", "settings.json")), '{"model": "x"}')
        self.assertFalse(os.path.exists(os.path.join(self.pipeline, CREDENTIALS)))

    def test_symlinked_claude_dir_in_state_refuses_and_leaves_target_alone(self):
        target = os.path.join(self.tmp.name, "link-target")
        os.makedirs(target)
        with open(os.path.join(target, CREDENTIALS), "w", encoding="utf-8") as f:
            f.write('{"token": "far"}')
        os.makedirs(self.state)
        os.symlink(target, os.path.join(self.state, ".claude"))
        self.seed_legacy()
        result = self.run_result()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("is a symlink", result.stderr)
        self.assertEqual(sorted(os.listdir(target)), [CREDENTIALS])
        self.assertEqual(self.read(os.path.join(target, CREDENTIALS)), '{"token": "far"}')
        self.assertTrue(os.path.islink(os.path.join(self.state, ".claude")))
        self.assertEqual(self.legacy_dirs(), [])

    def create_root_tool_items(self):
        """Create the three root tool items in the pipeline source dir, as the checkout has them."""
        for item in ROOT_TOOL_ITEMS:
            path = os.path.join(self.source, item)
            if item.endswith(".md"):
                with open(path, "w", encoding="utf-8") as f:
                    f.write("| tool | kind |\n")
            else:
                os.makedirs(path)

    def assert_root_tool_items_read_only(self, argv):
        """Each root tool item is mounted from the source dir at /root/.claude/ with :ro, and no such mount lacks it."""
        mounts = self.mounts(argv)
        for item in ROOT_TOOL_ITEMS:
            self.assertIn(f"{self.source}/{item}:/root/.claude/{item}:ro", mounts)
        for m in mounts:
            _, _, rest = m.partition(":")
            dst, _, opts = rest.partition(":")
            if any(dst == f"/root/.claude/{item}" for item in ROOT_TOOL_ITEMS):
                self.assertEqual(opts, "ro", m)

    def test_root_tool_items_mounted_read_only(self):
        self.create_root_tool_items()
        argv = self.run_script()
        self.assert_root_tool_items_read_only(argv)

    def test_entrypoint_root_xtools_runs_from_read_only_tools_mount(self):
        with open(ENTRYPOINT, encoding="utf-8") as f:
            text = f.read()
        line = next(ln for ln in text.splitlines() if "xtools.py check --install" in ln)
        script = line.split("python3 -I ", 1)[1].split()[0]
        self.assertTrue(script.startswith("/root/.claude/tools/"), script)
        rel = script[len("/root/.claude/") :]
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "agent-pipeline", rel)), rel)
        for item in ROOT_TOOL_ITEMS:
            self.assertTrue(os.path.exists(os.path.join(ROOT, "agent-pipeline", item)), item)

    def test_mount_without_ro_fails_root_tool_boundary_check(self):
        old = "/root/.claude/$item:ro"
        with open(self.script, encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(text.count(old), 1)
        with open(self.script, "w", encoding="utf-8") as f:
            f.write(text.replace(old, "/root/.claude/$item"))
        self.create_root_tool_items()
        argv = self.run_script()
        with self.assertRaises(AssertionError):
            self.assert_root_tool_items_read_only(argv)


if __name__ == "__main__":
    unittest.main()
