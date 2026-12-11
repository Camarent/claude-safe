"""run.sh --firewall: opt-in argv (NET_ADMIN, env flag, read-only merged allowlist); default argv unchanged."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.dirname(TOOLS))
RUN_SH = os.path.join(ROOT, "run.sh")
ALLOW_LIST = os.path.join(ROOT, "firewall-allow.txt")
HOST_PATTERN = re.compile(r"^(\*\.)?[a-z0-9.-]+$")
ALLOW_MOUNT_SUFFIX = ":/etc/claude-safe/firewall-allow.txt:ro"
ANTHROPIC_API_HOST = "api.anthropic.com"
NPM_HOST = "registry.npmjs.org"
IPV6_OFF = "net.ipv6.conf.all.disable_ipv6=1"

# Fake docker: `info` and `images` succeed (the image counts as built), `run` records its argv and
# copies the allowlist mount source (removed by run.sh's EXIT trap) to FAKE_ALLOW, then exits 0.
FAKE_DOCKER = """#!/usr/bin/env bash
case "$1" in
    images) echo fake-image-id ;;
    run)
        printf '%s\\n' "$@" > "$FAKE_ARGV"
        for a in "$@"; do
            case "$a" in
                *"__SUFFIX__") cp "${a%__SUFFIX__}" "$FAKE_ALLOW" ;;
            esac
        done
        ;;
esac
exit 0
""".replace("__SUFFIX__", ALLOW_MOUNT_SUFFIX)


class RunFirewallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = os.path.join(self.tmp.name, "home")
        self.bin = os.path.join(self.tmp.name, "bin")
        self.work = os.path.join(self.tmp.name, "work")
        for d in (self.home, self.bin, self.work):
            os.makedirs(d)
        # run.sh reads firewall-allow.txt from its own dir: run a copy next to a copy of the list.
        self.script = os.path.join(self.tmp.name, "run.sh")
        shutil.copy(RUN_SH, self.script)
        shutil.copy(ALLOW_LIST, os.path.join(self.tmp.name, "firewall-allow.txt"))
        self.argv_file = os.path.join(self.tmp.name, "argv")
        self.allow_copy = os.path.join(self.tmp.name, "allow-copy")
        fake = os.path.join(self.bin, "docker")
        with open(fake, "w", encoding="utf-8") as f:
            f.write(FAKE_DOCKER)
        os.chmod(fake, 0o755)
        fake_gh = os.path.join(self.bin, "gh")
        with open(fake_gh, "w", encoding="utf-8") as f:
            f.write("#!/usr/bin/env bash\nexit 1\n")
        os.chmod(fake_gh, 0o755)

    def run_script(self, *flags):
        """Run the copied run.sh with the fake docker; return (docker argv, mounted allowlist lines or [])."""
        env = {
            "PATH": self.bin + os.pathsep + os.environ.get("PATH", ""),
            "HOME": self.home,
            "FAKE_ARGV": self.argv_file,
            "FAKE_ALLOW": self.allow_copy,
        }
        result = subprocess.run(
            [shutil.which("bash") or "bash", self.script, *flags],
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
            argv = f.read().splitlines()
        allow = []
        if os.path.exists(self.allow_copy):
            with open(self.allow_copy, encoding="utf-8") as f:
                allow = f.read().splitlines()
        return argv, allow

    @staticmethod
    def without_session_name(argv):
        i = argv.index("--name")
        return argv[:i] + argv[i + 2 :]

    @staticmethod
    def has_pair(argv, flag, value):
        return any(argv[i] == flag and argv[i + 1] == value for i in range(len(argv) - 1))

    @staticmethod
    def has_allow_mount(argv):
        return any(a.endswith(ALLOW_MOUNT_SUFFIX) for a in argv)

    def test_default_argv_has_no_firewall_args(self):
        argv, allow = self.run_script()
        self.assertNotIn("NET_ADMIN", argv)
        self.assertNotIn("--cap-add", argv)
        self.assertFalse(self.has_pair(argv, "-e", "CLAUDE_SAFE_FIREWALL=1"))
        self.assertFalse(self.has_pair(argv, "--sysctl", IPV6_OFF))
        self.assertFalse(self.has_allow_mount(argv))
        self.assertEqual(allow, [])

    def test_firewall_flag_adds_net_admin_env_and_allow_mount(self):
        argv, _ = self.run_script("--firewall")
        self.assertTrue(self.has_pair(argv, "--cap-add", "NET_ADMIN"))
        self.assertTrue(self.has_pair(argv, "-e", "CLAUDE_SAFE_FIREWALL=1"))
        self.assertTrue(self.has_allow_mount(argv))

    def test_firewall_flag_disables_ipv6_in_container(self):
        argv, _ = self.run_script("--firewall")
        self.assertTrue(self.has_pair(argv, "--sysctl", IPV6_OFF))

    def test_firewall_flag_mounts_read_only_merged_list(self):
        _, allow = self.run_script("--firewall")
        self.assertIn(ANTHROPIC_API_HOST, allow)
        self.assertIn(NPM_HOST, allow)

    def test_firewall_argv_is_default_argv_plus_firewall_args(self):
        default_argv, _ = self.run_script()
        firewall_argv, _ = self.run_script("--firewall")
        # the session name carries the pid and time: compare everything else
        default_argv = self.without_session_name(default_argv)
        firewall_argv = self.without_session_name(firewall_argv)
        # the firewall block is one contiguous run of eight argv items: --cap-add NET_ADMIN -e FLAG -v MOUNT --sysctl IPV6_OFF
        start = firewall_argv.index("--cap-add")
        self.assertEqual(firewall_argv[start + 1], "NET_ADMIN")
        self.assertEqual(firewall_argv[start + 2], "-e")
        self.assertEqual(firewall_argv[start + 3], "CLAUDE_SAFE_FIREWALL=1")
        self.assertEqual(firewall_argv[start + 4], "-v")
        self.assertEqual(firewall_argv[start + 6], "--sysctl")
        self.assertEqual(firewall_argv[start + 7], IPV6_OFF)
        self.assertEqual(firewall_argv[:start] + firewall_argv[start + 8 :], default_argv)

    def test_user_file_entries_appear_in_merged_list(self):
        conf = os.path.join(self.home, ".config", "claude-safe")
        os.makedirs(conf)
        with open(os.path.join(conf, "firewall-allow.txt"), "w", encoding="utf-8") as f:
            f.write("# my hosts\nuser.example.test  # inline comment\n*.example.test\n")
        _, allow = self.run_script("--firewall")
        self.assertIn("user.example.test", allow)
        self.assertIn("*.example.test", allow)
        self.assertNotIn("# my hosts", allow)
        self.assertNotIn("inline comment", " ".join(allow))
        # tracked entries come first, user entries after them
        self.assertLess(allow.index(ANTHROPIC_API_HOST), allow.index("user.example.test"))

    def test_merged_list_has_no_comments_blanks_or_duplicates(self):
        conf = os.path.join(self.home, ".config", "claude-safe")
        os.makedirs(conf)
        with open(os.path.join(conf, "firewall-allow.txt"), "w", encoding="utf-8") as f:
            f.write(f"{NPM_HOST}\n\n{ANTHROPIC_API_HOST}\n")
        _, allow = self.run_script("--firewall")
        self.assertTrue(all(line and not line.startswith("#") for line in allow))
        self.assertEqual(len(allow), len(set(allow)))
        self.assertEqual(allow.count(NPM_HOST), 1)

    def test_firewall_list_hosts_are_valid(self):
        with open(ALLOW_LIST, encoding="utf-8") as f:
            lines = [line.strip() for line in f]
        hosts = [line for line in lines if line and not line.startswith("#")]
        self.assertTrue(hosts)
        for host in hosts:
            self.assertRegex(host, HOST_PATTERN)
        self.assertIn(ANTHROPIC_API_HOST, hosts)
        self.assertIn(NPM_HOST, hosts)


ENTRYPOINT = os.path.join(ROOT, "entrypoint.sh")
PRINT_RESOLVER = "10.0.0.53"
PRINT_ALLOW = "# comment\napi.anthropic.com  # trailing\n*.example.com\n\n"


def run_firewall_print(test, allow_text):
    """Run entrypoint.sh in print mode on a temp allowlist and resolv file; return the printed lines."""
    tmp = tempfile.mkdtemp()
    test.addCleanup(shutil.rmtree, tmp, True)
    allow = os.path.join(tmp, "allow.txt")
    resolv = os.path.join(tmp, "resolv.conf")
    with open(allow, "w", encoding="utf-8") as f:
        f.write(allow_text)
    with open(resolv, "w", encoding="utf-8") as f:
        f.write(f"nameserver {PRINT_RESOLVER}\n")
    env = dict(os.environ, CLAUDE_SAFE_FIREWALL_PRINT="1", CLAUDE_SAFE_RESOLV_CONF=resolv)
    done = subprocess.run(["bash", ENTRYPOINT, allow], env=env, capture_output=True, text=True, check=False)
    test.assertEqual(done.returncode, 0, done.stderr)
    return done.stdout.splitlines()


def filter_regexes(lines):
    start = lines.index("# filter")
    return lines[start + 1 : lines.index("# iptables")]


class EntrypointFirewallPrintTest(unittest.TestCase):
    def test_filter_denies_by_default(self):
        lines = run_firewall_print(self, PRINT_ALLOW)
        self.assertIn("FilterDefaultDeny Yes", lines)
        self.assertIn('Filter "/etc/tinyproxy/filter"', lines)

    def test_connect_tunnels_only_to_port_443(self):
        lines = run_firewall_print(self, PRINT_ALLOW)
        self.assertIn("ConnectPort 443", lines)
        self.assertEqual([line for line in lines if line.startswith("ConnectPort ")], ["ConnectPort 443"])

    def test_listed_host_matches_and_unlisted_host_does_not(self):
        regexes = filter_regexes(run_firewall_print(self, PRINT_ALLOW))
        matches = [rx for rx in regexes if re.search(rx, "api.anthropic.com")]
        self.assertTrue(matches, regexes)
        self.assertFalse([rx for rx in regexes if re.search(rx, "api-anthropic.com.evil.net")], regexes)
        self.assertFalse([rx for rx in regexes if re.search(rx, "apiXanthropicXcom")], regexes)

    def test_wildcard_host_matches_subdomains_only(self):
        regexes = filter_regexes(run_firewall_print(self, PRINT_ALLOW))
        self.assertTrue([rx for rx in regexes if re.search(rx, "a.b.example.com")], regexes)
        self.assertFalse([rx for rx in regexes if re.search(rx, "example.com.evil.net")], regexes)

    def test_rules_end_in_drop_and_proxy_uid_is_allowed(self):
        lines = run_firewall_print(self, PRINT_ALLOW)
        rules = lines[lines.index("# iptables") + 1 :]
        self.assertEqual(rules[-1], "iptables -A OUTPUT -j DROP")
        self.assertIn("iptables -A OUTPUT -m owner --uid-owner tinyproxy -j ACCEPT", rules)
        self.assertIn(f"iptables -A OUTPUT -p udp -d {PRINT_RESOLVER} --dport 53 -j ACCEPT", rules)

    def test_setpriv_line_has_bounding_set_and_session_exec(self):
        with open(ENTRYPOINT, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("--bounding-set=-net_admin,-net_raw", text)
        self.assertIn('exec setpriv "${privArgs[@]}" env "${sessionEnv[@]}" "$0" "$@"', text)


if __name__ == "__main__":
    unittest.main()
