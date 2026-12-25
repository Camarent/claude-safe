"""cs-later in the guard: agents may run its add and list subcommands only; the lead runs every subcommand; the unattended loop script is lead-only."""

import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cmd_guard
from cmd_guard_rules import later_why
from pipeline.configuration import BASH_ALLOW, DEFAULT_FLAGS, LATER_AGENT_SUBCOMMANDS, LATER_LOOP_SCRIPT, LATER_SCRIPT, LATER_WRAPPER

TOOLS = "/root/.claude/tools"  # a path only: the rule matches the script name, nothing is run
SCRIPT = f"python3 -I {TOOLS}/{LATER_SCRIPT}"
LOOP = f"python3 -I {TOOLS}/{LATER_LOOP_SCRIPT}"


def hook(payload):
    """-> stdout of cmd_guard.check() for one hook payload; the denial log is replaced by a mock so no file is written."""
    out = io.StringIO()
    with (
        mock.patch.object(cmd_guard, "denial_log", mock.MagicMock()),
        mock.patch.object(sys, "stdin", io.StringIO(json.dumps(payload))),
        contextlib.redirect_stdout(out),
    ):
        cmd_guard.check()
    return out.getvalue()


class LaterGuardTest(unittest.TestCase):
    def test_c1_allowlist_holds_cs_later_only_by_subcommand(self):
        for sub in LATER_AGENT_SUBCOMMANDS:
            self.assertIn(f"{LATER_WRAPPER} {sub}", BASH_ALLOW)
            self.assertIn(f"{LATER_WRAPPER} {sub} *", BASH_ALLOW)
            self.assertIn(f"'Bash({LATER_WRAPPER} {sub} *)'", DEFAULT_FLAGS)
        self.assertNotIn(f"{LATER_WRAPPER} *", BASH_ALLOW)
        self.assertNotIn(f"'Bash({LATER_WRAPPER} *)'", DEFAULT_FLAGS)

    def test_c2_agent_denied_for_other_subcommands(self):
        for cmd in (
            f"{LATER_WRAPPER} remove 3",
            f"{SCRIPT} clear --id 3",
            f"cd wt && {LATER_WRAPPER} remove 3",
            f"echo ok; {LATER_WRAPPER} remove 3",
            f"bash -c '{LATER_WRAPPER} remove 3'",
            f"echo $({LATER_WRAPPER} remove 3)",
            f"echo `{LATER_WRAPPER} remove 3`",
            LATER_WRAPPER,
        ):
            self.assertEqual(cmd_guard.verdict_rule(cmd, True)[0], "later", cmd)
            self.assertIn(LATER_WRAPPER, cmd_guard.verdict(cmd, True), cmd)

    def test_c3_agent_denied_the_loop_script(self):
        for cmd in (LOOP, f"{LOOP} run", f"cd wt && {LOOP} run"):
            self.assertEqual(cmd_guard.verdict_rule(cmd, True)[0], "later", cmd)

    def test_c4_lead_not_denied_by_the_later_rule(self):
        for cmd in (f"{LATER_WRAPPER} remove 3", f"{SCRIPT} clear --id 3", LOOP, f"{LOOP} run"):
            self.assertEqual(cmd_guard.verdict(cmd), "", cmd)

    def test_c5_agent_add_and_list_pass(self):
        for cmd in (
            f"{LATER_WRAPPER} add --problem 'close the gap'",
            f'{LATER_WRAPPER} add --problem "close the gap"',
            f"{LATER_WRAPPER} list",
            f"{SCRIPT} list",
            f"cd wt && {LATER_WRAPPER} add --problem close",
        ):
            self.assertEqual(cmd_guard.verdict(cmd, True), "", cmd)

    def test_c6_rule_lives_in_rules_and_names_subcommands(self):
        why = later_why([f"{LATER_WRAPPER} remove 3"])
        self.assertIn(LATER_WRAPPER, why)
        for sub in LATER_AGENT_SUBCOMMANDS:
            self.assertIn(sub, why)
        self.assertEqual(later_why([f"{LATER_WRAPPER} list"]), "")

    def test_hook_payload_with_agent_type_denies_and_lead_passes(self):
        cmd = f"{LATER_WRAPPER} remove 3"
        self.assertIn('"permissionDecision": "deny"', hook({"tool_input": {"command": cmd}, "agent_type": "dev"}))
        self.assertEqual(hook({"tool_input": {"command": cmd}}), "")
        self.assertEqual(hook({"tool_input": {"command": f"{LATER_WRAPPER} add --problem x"}, "agent_type": "dev"}), "")


if __name__ == "__main__":
    unittest.main()
