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
CREDENTIALS = ".credentials.json"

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
        self.argv_file = os.path.join(self.tmp.name, "argv")
        fake = os.path.join(self.bin, "docker")
        with open(fake, "w", encoding="utf-8") as f:
            f.write(FAKE_DOCKER)
        os.chmod(fake, 0o755)
        fake_gh = os.path.join(self.bin, "gh")
        with open(fake_gh, "w", encoding="utf-8") as f:
            f.write("#!/usr/bin/env bash\nexit 1\n")
        os.chmod(fake_gh, 0o755)

    def run_script(self):
        """Run the copied run.sh with the fake docker; returns the docker argv."""
        env = {
            "PATH": self.bin + os.pathsep + os.environ.get("PATH", ""),
            "HOME": self.home,
            "FAKE_ARGV": self.argv_file,
            "CLAUDE_SAFE_HOME": self.state,
        }
        result = subprocess.run(
            [shutil.which("bash") or "bash", self.script],
            check=False,
            cwd=self.work,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with open(self.argv_file, encoding="utf-8") as f:
            return f.read().splitlines()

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
        self.assertIn(f"{self.pipeline}/agents:/root/.claude/agents:ro", mounts)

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


if __name__ == "__main__":
    unittest.main()
