"""Hooks in settings.json call guards by cs-* name (paths.json), and a missing wrapper blocks (exit 2) instead of failing open, except the write guard, which fails open."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CLAUDE = os.path.abspath(os.path.join(TOOLS, ".."))
sys.path.insert(0, TOOLS)
from pipeline import cmdindex as C

GUARDS = ("cmd-guard", "review-guard", "write-guard", "model-guard")
# Guards that fail open when their binary is missing (settings.json `exit 0`), on purpose: a missing write guard blocked every Edit and Write.
FAIL_OPEN_GUARDS = ("write-guard",)
# Full guard shape: presence check, then exec or a message block that exits 0 (fail open) or 2 (fail closed). {0} is the escaped name.
GUARD_SHAPE = r'command -v {0} >/dev/null 2>&1 (?:&& exec {0} )?\|\| \{{ echo "{0} not on PATH: [^"]*" >&2; exit [02]; \}}'
BLOCKED = 2
OK = 0
SH = "/bin/sh"


def hook_commands():
    with open(os.path.join(CLAUDE, "settings.json"), encoding="utf-8") as f:
        return C.hook_commands(json.load(f))


def cs_tokens(cmd):
    """Words of a hook command that name a cs-* command."""
    return [w for w in cmd.replace("&&", " ").replace("||", " ").split() if w.startswith(C.load()["prefix"])]


def unguarded_names(cmd):
    """cs-* names of a hook command that lack the full guard shape: `command -v NAME ... || { echo "NAME not on PATH: ..." >&2; exit N; }`."""
    return [w for w in cs_tokens(cmd) if not re.search(GUARD_SHAPE.format(re.escape(w)), cmd)]


class HookCommandsTest(unittest.TestCase):
    def test_guards_are_hooks_by_name(self):
        names = {w for c in hook_commands() for w in cs_tokens(c)}
        index = C.load()
        for key in GUARDS:
            self.assertIn(C.command_name(index, key), names, f"{key} hook missing")

    def test_every_cs_name_is_an_index_command(self):
        index = C.load()
        known = {n for k in index["commands"] for n in C.names_for(index, k)}
        for cmd in hook_commands():
            for w in cs_tokens(cmd):
                self.assertIn(w, known, f"hook names unknown command {w}")

    def test_no_container_path_in_hooks(self):
        for cmd in hook_commands():
            self.assertNotIn("/root/.claude/tools", cmd)

    def test_missing_wrapper_blocks(self):
        empty = tempfile.mkdtemp(prefix="hookpath-")
        self.addCleanup(shutil.rmtree, empty, True)
        index = C.load()
        fail_open = {C.command_name(index, key) for key in FAIL_OPEN_GUARDS}
        for cmd in hook_commands():
            if not cs_tokens(cmd) or fail_open & set(cs_tokens(cmd)):
                continue
            done = subprocess.run([SH, "-c", cmd], check=False, env={"PATH": empty}, capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
            # cs-write-guard fails open by design (fix(hooks): a missing write guard must not block every Edit)
            want = OK if "cs-write-guard" in cs_tokens(cmd) else BLOCKED
            self.assertEqual(done.returncode, want, f"{cmd!r}: {done.stderr}")

    def test_fail_open_guard_exits_zero_without_output(self):
        empty = tempfile.mkdtemp(prefix="hookpath-")
        self.addCleanup(shutil.rmtree, empty, True)
        index = C.load()
        fail_open = {C.command_name(index, key) for key in FAIL_OPEN_GUARDS}
        checked = 0
        for cmd in hook_commands():
            if not fail_open & set(cs_tokens(cmd)):
                continue
            checked += 1
            done = subprocess.run([SH, "-c", cmd], check=False, env={"PATH": empty}, capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
            self.assertEqual(done.returncode, OK, f"{cmd!r}: {done.stderr}")
            self.assertEqual(done.stdout, "", f"{cmd!r}")
            self.assertIn(f"{C.command_name(index, FAIL_OPEN_GUARDS[0])} not on PATH", done.stderr, f"{cmd!r}")
        self.assertGreater(checked, 0, "no fail-open guard hook found")

    def test_checker_flags_bare_binary(self):
        self.assertEqual(unguarded_names("cs-cmd-guard --check"), ["cs-cmd-guard"])

    def test_real_hooks_have_guard_form(self):
        for cmd in hook_commands():
            self.assertEqual(unguarded_names(cmd), [], f"{cmd!r}")


if __name__ == "__main__":
    unittest.main()
