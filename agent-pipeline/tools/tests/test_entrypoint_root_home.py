"""entrypoint.sh root phase runs its tools under a fresh HOME, not the persistent home."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.dirname(TOOLS))
ENTRYPOINT = os.path.join(ROOT, "entrypoint.sh")
BASH = shutil.which("bash") or "/bin/bash"
CONTAINER_HOME = "/root"  # sessionEnv HOME given back to the session by setpriv
PERSISTENT_HOME_LINE = 'export HOME="$rootHome"\n'
CLAUDE_UPDATE_LOG = "/tmp/claude-update.log"
XTOOLS_APT_LOG = "/tmp/xtools-apt.log"

# Stub that records its HOME and whether that directory exists at call time.
LOGGING_STUB = (
    "#!/bin/sh\n"
    'if [ -d "$HOME" ]; then exists=yes; else exists=no; fi\n'
    'printf \'HOME=%s\\nexists=%s\\n\' "$HOME" "$exists" > "$STUB_LOG_DIR/{name}.log"\n'
    "{reply}"
    "exit 0\n"
)
NOOP_STUB = "#!/bin/sh\nexit 0\n"
ID_STUB = "#!/bin/sh\necho 0\n"
SETPRIV_STUB = '#!/bin/sh\nprintf \'%s\\n\' "$@" > "$STUB_LOG_DIR/setpriv.log"\nexit 0\n'
MKTEMP_FAILS_STUB = "#!/bin/sh\nexit 1\n"


class EntrypointRootHomeTest(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="entrypoint-root-home-")
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)
        self.stubs = os.path.join(self.work, "bin")
        self.logs = os.path.join(self.work, "logs")
        self.tmp = os.path.join(self.work, "tmp")
        self.persistent_home = os.path.join(self.work, "persistent-home")
        for path in (self.stubs, self.logs, self.tmp, self.persistent_home):
            os.mkdir(path)
        with open(ENTRYPOINT, encoding="utf-8") as handle:
            self.script_text = handle.read()

    def _write_stub(self, name, body):
        path = os.path.join(self.stubs, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(body)
        os.chmod(path, 0o755)

    def _run(self, script_text, extra_stubs=None, extra_env=None):
        for name in ("id", "groupmod", "usermod", "mkdir", "find", "chown"):
            self._write_stub(name, ID_STUB if name == "id" else NOOP_STUB)
        self._write_stub("npm", LOGGING_STUB.format(name="npm", reply=""))
        self._write_stub("claude", LOGGING_STUB.format(name="claude", reply="echo 1.0.0\n"))
        self._write_stub("python3", LOGGING_STUB.format(name="python3", reply=""))
        self._write_stub("setpriv", SETPRIV_STUB)
        for name, body in (extra_stubs or {}).items():
            self._write_stub(name, body)
        script = os.path.join(self.work, "entrypoint.sh")
        temp_script = script_text.replace(CLAUDE_UPDATE_LOG, os.path.join(self.logs, "claude-update.log"))
        temp_script = temp_script.replace(XTOOLS_APT_LOG, os.path.join(self.logs, "xtools-apt.log"))
        with open(script, "w", encoding="utf-8") as handle:
            handle.write(temp_script)
        env = {
            "PATH": os.pathsep.join([self.stubs, "/usr/bin", "/bin"]),
            "HOME": self.persistent_home,
            "TMPDIR": self.tmp,
            "STUB_LOG_DIR": self.logs,
            "HOST_UID": "1000",
            "HOST_GID": "1000",
            **(extra_env or {}),
        }
        return subprocess.run([BASH, script], env=env, capture_output=True, text=True, timeout=60, check=False)

    def _stub_log(self, name):
        path = os.path.join(self.logs, name + ".log")
        if not os.path.isfile(path):
            self.fail(f"{name} stub never ran: no {path}")
        with open(path, encoding="utf-8") as handle:
            return dict(line.rstrip("\n").split("=", 1) for line in handle)

    def _assert_fresh_root_home(self):
        npm = self._stub_log("npm")
        claude = self._stub_log("claude")
        for seen in (npm, claude):
            self.assertEqual(seen["exists"], "yes", "root HOME must exist when the tool runs")
            self.assertNotEqual(seen["HOME"], self.persistent_home, "root tool ran with the persistent home")
            self.assertNotEqual(seen["HOME"], CONTAINER_HOME, "root tool ran with the container home")
        self.assertEqual(npm["HOME"], claude["HOME"])

    def test_root_tools_run_under_fresh_home_and_session_gets_container_home(self):
        result = self._run(self.script_text)
        self.assertEqual(result.returncode, 0, result.stderr)
        self._assert_fresh_root_home()
        with open(os.path.join(self.logs, "setpriv.log"), encoding="utf-8") as handle:
            setpriv_args = handle.read().splitlines()
        self.assertIn(f"HOME={CONTAINER_HOME}", setpriv_args)

    def test_root_home_is_removed_before_the_session_starts(self):
        result = self._run(self.script_text)
        self.assertEqual(result.returncode, 0, result.stderr)
        npm_home = self._stub_log("npm")["HOME"]
        self.assertFalse(os.path.exists(npm_home), "root HOME outlived the root phase: " + npm_home)
        self.assertTrue(os.path.isdir(self.persistent_home), "persistent home must stay")

    def test_without_home_export_the_fresh_home_check_fails(self):
        self.assertIn(PERSISTENT_HOME_LINE, self.script_text)
        mutant = self.script_text.replace(PERSISTENT_HOME_LINE, "")
        self._run(mutant)
        with self.assertRaises(AssertionError):
            self._assert_fresh_root_home()

    def test_early_exit_in_root_phase_still_removes_the_root_home(self):
        # firewall_start fails on a resolv file without a nameserver: the session never starts
        resolv = os.path.join(self.work, "resolv.conf")
        with open(resolv, "w", encoding="utf-8") as handle:
            handle.write("# no nameserver\n")
        result = self._run(self.script_text, extra_env={"CLAUDE_SAFE_FIREWALL": "1", "CLAUDE_SAFE_RESOLV_CONF": resolv})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("session not started", result.stderr)
        npm_home = self._stub_log("npm")["HOME"]
        self.assertFalse(os.path.exists(npm_home), "root HOME survived an early exit: " + npm_home)

    def test_mktemp_failure_stops_root_phase_before_any_root_tool(self):
        result = self._run(self.script_text, extra_stubs={"mktemp": MKTEMP_FAILS_STUB})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("mktemp -d", result.stderr)
        for name in ("npm", "claude", "setpriv"):
            self.assertFalse(os.path.exists(os.path.join(self.logs, name + ".log")), name + " ran")


if __name__ == "__main__":
    unittest.main()
