"""cmd_guard busy-loop rule: a shell loop whose body does no work (empty, or only `:`, `true`, `continue`) is denied; a sleeping loop, a real-work loop and quoted text pass. The tests pass command strings to verdict_rule only; no command runs."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cmd_guard


class BusyLoopTest(unittest.TestCase):
    def test_loop_with_no_op_body_is_denied(self):
        for cmd in (
            "while true; do :; done",
            "while true; do true; done",
            "until false; do continue; done",
            "while :; do :; done",
            "while true; do done",
            "for ((;;)); do :; done",
            "while true; do :; done &",
            "while true; do : & done",
            "while true; do while true; do :; done; done",
            "while true\ndo\n  :\ndone",
            "if true; then while true; do :; done; fi",
            "for f in *; do until false; do :; done; done",
        ):
            with self.subTest(cmd=cmd):
                rule, why = cmd_guard.verdict_rule(cmd)
                self.assertEqual(rule, "busy_loop", cmd)
                self.assertIn("sleep", why)

    def test_loop_with_no_op_body_is_denied_inside_shell_c(self):
        for cmd in ("bash -c 'while true; do :; done'", 'sh -c "until false; do true; done"'):
            with self.subTest(cmd=cmd):
                self.assertEqual(cmd_guard.verdict_rule(cmd)[0], "busy_loop", cmd)

    def test_prefixed_loop_with_no_op_body_is_denied(self):  # time, time -p, ! and a case arm's ) before the loop
        for cmd in (
            "time while true; do :; done",
            "time -p until false; do true; done",
            "! while true; do :; done",
            "case $x in a) while true; do :; done;; esac",
        ):
            with self.subTest(cmd=cmd):
                self.assertEqual(cmd_guard.verdict_rule(cmd)[0], "busy_loop", cmd)

    def test_prefixed_loop_that_sleeps_is_allowed(self):
        for cmd in (
            "time while true; do sleep 5; done",
            "time -p until test -f out; do sleep 2; done",
            "! while true; do sleep 5; done",
            "case $x in a) while true; do sleep 5; done;; esac",
        ):
            with self.subTest(cmd=cmd):
                self.assertEqual(cmd_guard.verdict(cmd), "", cmd)

    def test_prefix_word_without_a_separator_is_no_loop(self):  # decoy: `time` is an argument here, no loop starts
        self.assertEqual(cmd_guard.verdict("echo time while true do done"), "")

    def test_loop_that_sleeps_is_allowed(self):
        for cmd in ("while true; do sleep 5; done", "until test -f out; do sleep 2; done"):
            with self.subTest(cmd=cmd):
                self.assertEqual(cmd_guard.verdict(cmd), "", cmd)

    def test_loop_that_waits_in_its_head_is_allowed(self):
        for cmd in (
            "while sleep 5; do :; done",
            "until sleep 2 && test -f out; do :; done",
            "while read -r line; do :; done < f",
        ):
            with self.subTest(cmd=cmd):
                self.assertEqual(cmd_guard.verdict(cmd), "", cmd)

    def test_loop_that_does_work_is_allowed(self):
        for cmd in ("for ((i=0;i<3;i++)); do echo $i; done", 'while read line; do echo "$line"; done < f'):
            with self.subTest(cmd=cmd):
                self.assertEqual(cmd_guard.verdict(cmd), "", cmd)

    def test_loop_text_inside_quotes_is_allowed(self):  # decoy: a grep for the text is not a loop
        cmd = "grep 'while true; do :; done' notes.md"
        self.assertEqual(cmd_guard.verdict(cmd), "")

    def test_quoted_prose_with_loop_words_is_allowed(self):  # decoys: loop words inside quotes are text, not a loop
        for cmd in ('git commit -m "deny (while idle do done)"', "echo 'what to do while we do done'"):
            with self.subTest(cmd=cmd):
                self.assertEqual(cmd_guard.verdict(cmd), "", cmd)

    def test_comment_in_a_loop_body_is_no_work(self):
        for cmd in ("while true; do : # spin\ndone", "while true; do\n  # spin\n  :\ndone"):
            with self.subTest(cmd=cmd):
                self.assertEqual(cmd_guard.verdict_rule(cmd)[0], "busy_loop", cmd)

    def test_loop_text_inside_a_comment_is_allowed(self):
        self.assertEqual(cmd_guard.verdict("echo x # ; while true; do :; done"), "")

    def test_wait_word_as_an_argument_in_the_head_does_not_exempt(self):
        for cmd in ("until [ -f /tmp/read ]; do :; done", "while ! grep -q sleep log; do :; done"):
            with self.subTest(cmd=cmd):
                self.assertEqual(cmd_guard.verdict_rule(cmd)[0], "busy_loop", cmd)

    def test_wait_command_in_the_head_is_allowed(self):
        for cmd in ("while IFS= read -r l; do :; done < f", "while ! sleep 1; do :; done", "while wait -n; do :; done"):
            with self.subTest(cmd=cmd):
                self.assertEqual(cmd_guard.verdict(cmd), "", cmd)

    def test_command_name_starting_with_done_does_not_end_the_loop(self):
        self.assertEqual(cmd_guard.verdict("while true; do true; done-job; sleep 1; done"), "")


if __name__ == "__main__":
    unittest.main()
