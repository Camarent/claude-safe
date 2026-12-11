"""scripts/lint-tools.sh (shlint): a wrong checksum exits 2 and runs nothing; a present tool is not fetched again; the pins equal the CI workflow's.

The shell tests run the real script with a stub curl first on PATH and a temp DEV_UV_DIR; nothing reaches the network.
"""

import os
import re
import stat
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.support.tmpdirs import tracked_mkdtemp

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
LINT_SH = os.path.join(ROOT, "scripts", "lint-tools.sh")
CI_YML = os.path.join(ROOT, ".github", "workflows", "ci.yml")
DOCKERFILE = os.path.join(ROOT, "Dockerfile")

# a stub curl: logs its URL to CURL_LOG and writes CURL_BODY to the -o target; never touches the network
CURL_STUB = """#!/bin/sh
out=""
while [ $# -gt 0 ]; do
  case "$1" in
    -o) out="$2"; shift 2 ;;
    *) url="$1"; shift ;;
  esac
done
echo "$url" >> "$CURL_LOG"
printf '%s' "$CURL_BODY" > "$out"
"""

# a stand-in for an installed tool: exits 0 and records that it ran
FAKE_TOOL = """#!/bin/sh
echo "$(basename "$0")" >> "$TOOL_LOG"
"""


def _first_group(pattern, text):
    match = re.search(pattern, text, re.MULTILINE)
    if match is None:
        raise AssertionError(f"pin not found: {pattern}")
    return match.group(1)


def _write_exec(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(path, stat.S_IRWXU)


class LintToolsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tracked_mkdtemp()
        self.bin = os.path.join(self.tmp, "bin")
        self.uv = os.path.join(self.tmp, "uv")
        self.tools = os.path.join(self.uv, "tools")
        self.curl_log = os.path.join(self.tmp, "curl.log")
        self.tool_log = os.path.join(self.tmp, "tool.log")
        os.makedirs(self.bin)
        _write_exec(os.path.join(self.bin, "curl"), CURL_STUB)

    def _lint(self, body):
        env = dict(os.environ)
        env.update(
            PATH=self.bin + os.pathsep + os.environ.get("PATH", ""),
            DEV_UV_DIR=self.uv,
            CURL_LOG=self.curl_log,
            CURL_BODY=body,
            TOOL_LOG=self.tool_log,
        )
        return subprocess.run([LINT_SH], env=env, capture_output=True, text=True, timeout=120, check=False)

    def _curl_calls(self):
        if not os.path.exists(self.curl_log):
            return []
        with open(self.curl_log, encoding="utf-8") as f:
            return f.read().split()

    def test_wrong_checksum_exits_two_and_runs_nothing(self):
        r = self._lint("not the released archive\n")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("sha256 mismatch", r.stderr)
        self.assertEqual(len(self._curl_calls()), 1)  # stops at the first bad tool, fetches nothing else
        self.assertFalse(os.path.exists(os.path.join(self.tools, "shellcheck")))
        self.assertFalse(os.path.exists(os.path.join(self.tools, "hadolint")))
        self.assertFalse(os.path.exists(self.tool_log))

    def test_present_tools_are_not_fetched_again(self):
        os.makedirs(self.tools)
        _write_exec(os.path.join(self.tools, "shellcheck"), FAKE_TOOL)
        _write_exec(os.path.join(self.tools, "hadolint"), FAKE_TOOL)
        r = self._lint("")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self._curl_calls(), [])
        with open(self.tool_log, encoding="utf-8") as f:
            self.assertEqual(f.read().split(), ["shellcheck", "hadolint"])

    def test_pins_equal_the_ci_workflow_pins(self):
        with open(LINT_SH, encoding="utf-8") as f:
            script = f.read()
        with open(CI_YML, encoding="utf-8") as f:
            ci = f.read()
        ci_version = _first_group(r"releases/download/(v[\d.]+)/hadolint-Linux-x86_64", ci)
        ci_sha = _first_group(r"([0-9a-f]{64})  \$RUNNER_TEMP/hadolint", ci)
        self.assertEqual(_first_group(r"^HADOLINT_VERSION=(\S+)", script), ci_version)
        self.assertEqual(_first_group(r"^HADOLINT_SHA256=([0-9a-f]{64})$", script), ci_sha)

    def test_version_check_runs_have_no_pipe(self):
        # hadolint DL4006: a pipe in a RUN hides the first command's failure; a double pipe (||) is allowed
        with open(DOCKERFILE, encoding="utf-8") as f:
            joined = re.sub(r"\\\n", " ", f.read())
        runs = re.findall(r"^RUN .*$", joined, re.MULTILINE)
        for probe in ("coverage --version", "mypy --version"):
            matches = [run for run in runs if probe in run]
            self.assertEqual(len(matches), 1, f"expected one RUN with {probe!r}, found {len(matches)}")
            self.assertIsNone(re.search(r"(?<!\|)\|(?!\|)", matches[0]), matches[0])


if __name__ == "__main__":
    unittest.main()
