import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cmd_guard
import cmd_guard_rules

Q = "python3 -I /root/.claude/tools/qrun.py --"


class CmdGuardParseTest(unittest.TestCase):
    def test_timeout_kill_after_value_is_skipped(self):
        # C1: `-k 5` is a flag with a value; the head is the test runner after the env assignment
        self.assertIn("env", cmd_guard.verdict("timeout -k 5 10 FOO=1 python3 qrun.py -- t"))

    def test_timeout_signal_value_is_skipped(self):
        self.assertIn("env", cmd_guard.verdict("timeout -s TERM 10 FOO=1 python3 qrun.py -- t"))

    def test_sh_c_body_with_escaped_inner_quotes_is_checked(self):
        # C2: the escaped quotes do not end the body early, so the piped qrun call is seen
        cmd = 'sh -c "cs-qrun -- x \\"a\\" | grep ok"'
        self.assertIn("pipe", cmd_guard.verdict(cmd))

    def test_plain_timeout_test_keeps_verdict(self):
        # C4 decoy: a plain test command behind timeout is still a test run with no env prefix
        self.assertEqual(cmd_guard.verdict("timeout 10 pytest"), "")

    def test_sh_c_single_quotes_keep_verdict(self):
        # C4 decoy: single-quoted body is literal, the `;` inside it is data
        self.assertEqual(cmd_guard.verdict(f"{Q} sh -c 'a; b | c'"), "")

    def test_python_m_backlog_store_call_is_refused(self):
        # the `-m` form runs the queue store module with no cs-backlog word: same refusal as the `-c` form
        for cmd in ("python3 -I -m cs_backlog block 3", "python3 -m cs_backlog close 3", "python3 -mcs_backlog block 3", "python3 -m backlog_loop run"):
            with self.subTest(cmd=cmd):
                self.assertNotEqual(cmd_guard_rules.backlog_why([cmd]), "")
                self.assertEqual(cmd_guard.verdict_rule(cmd, True)[0], "backlog")

    def test_python_script_add_and_list_still_pass(self):
        # the script-path form of add and list stays allowed for an agent; the `-m cs_backlog add`/`list` form is refused on purpose (test_python_m_backlog_store_call_is_refused)
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cs_backlog.py")
        for sub in ("add --kind nit --problem p --done d", "list"):
            with self.subTest(sub=sub):
                self.assertEqual(cmd_guard_rules.backlog_why([f"python3 -I {script} {sub}"]), "")
