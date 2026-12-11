"""Image and entrypoint firewall: the Dockerfile installs iptables; firewall_start runs fail-closed."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.dirname(TOOLS))
DOCKERFILE = os.path.join(ROOT, "Dockerfile")
ENTRYPOINT = os.path.join(ROOT, "entrypoint.sh")
APT_START = "RUN apt-get update && apt-get install"
APT_WORDS = {"RUN", "apt-get", "update", "install", "&&"}
PRINT_MARKER = "# Print mode:"
LAST_RULE = "-A OUTPUT -j DROP"

# Fake tinyproxy (the shebang is added per test, pointing at the real bash): logs argv to FAKE_LOG.
FAKE_TINYPROXY = """echo "tinyproxy $*" >> "$FAKE_LOG"
exit 0
"""

# Fake iptables: logs argv to FAKE_LOG; exits with FAKE_IPTABLES_EXIT (default 0).
FAKE_IPTABLES = """echo "iptables $*" >> "$FAKE_LOG"
exit "${FAKE_IPTABLES_EXIT:-0}"
"""


def real_tool(name: str) -> str:
    """Absolute path of a host tool; the test cannot run without it."""
    path = shutil.which(name)
    if path is None:
        raise RuntimeError(f"{name} missing on the test host")
    return path


def apt_block_packages(text: str) -> set[str]:
    """Package tokens of the first apt install block: from the APT_START line up to the next '&&' or 'RUN' line."""
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if line.startswith(APT_START)]
    if not starts:
        return set()
    block = [lines[starts[0]]]
    for line in lines[starts[0] + 1 :]:
        stripped = line.strip()
        if stripped.startswith("&&") or stripped.startswith("RUN"):
            break
        if stripped.startswith("#"):
            continue
        block.append(line)
    tokens: list[str] = []
    for line in block:
        tokens.extend(line.replace("\\", " ").split())
    return {t for t in tokens if not t.startswith("-") and t not in APT_WORDS}


class DockerfileAptTest(unittest.TestCase):
    def test_first_apt_block_installs_tinyproxy_and_iptables(self):
        with open(DOCKERFILE, encoding="utf-8") as fh:
            packages = apt_block_packages(fh.read())
        self.assertIn("tinyproxy", packages)
        self.assertIn("iptables", packages)

    def test_decoy_iptables_in_comment_or_later_run_is_not_reported(self):
        text = (
            "RUN apt-get update && apt-get install -y --no-install-recommends \\\n"
            "    tinyproxy \\\n"
            "    # iptables\n"
            "    procps\n"
            "RUN apt-get install -y iptables\n"
        )
        packages = apt_block_packages(text)
        self.assertIn("tinyproxy", packages)
        self.assertNotIn("iptables", packages)


class FirewallStartTest(unittest.TestCase):
    def setUp(self):
        self.workdir = tempfile.mkdtemp(prefix="fwstart-")
        self.addCleanup(shutil.rmtree, self.workdir, ignore_errors=True)
        self.bin_dir = os.path.join(self.workdir, "bin")
        self.etc = os.path.join(self.workdir, "etc")
        self.log = os.path.join(self.workdir, "calls.log")
        os.makedirs(self.bin_dir)
        os.makedirs(self.etc)
        self.allow = os.path.join(self.etc, "allow.txt")
        self.resolv = os.path.join(self.etc, "resolv.conf")
        with open(self.allow, "w", encoding="utf-8") as fh:
            fh.write("api.example.test\n")
        with open(self.resolv, "w", encoding="utf-8") as fh:
            fh.write("nameserver 10.0.0.53\n")
        for name in ("awk", "cat", "mkdir", "dirname"):
            os.symlink(real_tool(name), os.path.join(self.bin_dir, name))
        self.bash = real_tool("bash")
        self.write_fake("tinyproxy", FAKE_TINYPROXY)
        with open(ENTRYPOINT, encoding="utf-8") as fh:
            entry = fh.read()
        self.assertEqual(entry.count(PRINT_MARKER), 1)
        self.head = entry[: entry.index(PRINT_MARKER)]

    def write_fake(self, name, body):
        path = os.path.join(self.bin_dir, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(f"#!{self.bash}\n" + body)
        os.chmod(path, 0o755)

    def run_start(self, iptables_exit: int | None = 0):
        """Run firewall_start; iptables_exit None leaves iptables out of PATH."""
        if iptables_exit is not None:
            self.write_fake("iptables", FAKE_IPTABLES)
        overrides = (
            f"FIREWALL_TINYPROXY_CONF={os.path.join(self.etc, 'tinyproxy', 'tinyproxy.conf')}\n"
            f"FIREWALL_FILTER={os.path.join(self.etc, 'tinyproxy', 'filter')}\n"
            f"FIREWALL_ALLOWLIST={self.allow}\n"
            f"FIREWALL_RESOLV_CONF={self.resolv}\n"
        )
        script = self.head + overrides + "firewall_start\n"
        env = {"HOME": self.workdir, "PATH": self.bin_dir, "FAKE_LOG": self.log, "FAKE_IPTABLES_EXIT": str(iptables_exit)}
        return subprocess.run([self.bash, "-c", script], env=env, capture_output=True, text=True, timeout=60, check=False)

    def iptables_lines(self):
        with open(self.log, encoding="utf-8") as fh:
            return [line.strip() for line in fh if line.startswith("iptables ")]

    def test_all_fakes_succeed_exit_zero_and_drop_is_last(self):
        result = self.run_start(iptables_exit=0)
        self.assertEqual(result.returncode, 0, result.stderr)
        rules = self.iptables_lines()
        self.assertTrue(rules)
        self.assertEqual(rules[-1], f"iptables {LAST_RULE}")

    def test_iptables_failure_fails_closed(self):
        result = self.run_start(iptables_exit=1)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("session not started", result.stderr)

    def test_no_iptables_in_path_fails_closed(self):
        result = self.run_start(iptables_exit=None)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("session not started", result.stderr)


if __name__ == "__main__":
    unittest.main()
