import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cmd_guard

Q = "python3 -I /root/.claude/tools/qrun.py --"


class CmdGuardTailPipeTest(unittest.TestCase):
    def test_last_pipe_into_head_tail_or_wc_allowed(self):  # C1: the output trim after qrun
        for ok in (
            "cs-qrun -- pytest | tail -5",
            "cs-qrun -- pytest | head -n 20",
            "cs-qrun -- pytest | wc -l",
            f"{Q} pytest | tail -5",
            "cd wt && cs-qrun -- pytest | tail -5",
            "cs-qrun -- pytest | /usr/bin/tail -5",
        ):
            self.assertEqual(cmd_guard.verdict(ok), "", ok)

    def test_decoys_stay_denied(self):  # C1: other command, pipe in the middle, redirect, substitution, not last
        for bad in (
            "cs-qrun -- pytest | grep ok",
            "cs-qrun -- pytest | sort | tail -5",
            "cs-qrun -- pytest | head | tail",
            "cs-qrun -- pytest | tail -5 > out.txt",
            "cs-qrun -- pytest | tail $(cat f)",
            "cs-qrun -- pytest | tail -5 && ls",
            "cs-qrun -- pytest | tail -5; ls",
            "cs-qrun -- pytest | tail -5 || true",
            "cs-qrun -- pytest && ls d | wc",  # the pipe does not follow the qrun call
        ):
            self.assertIn("pipe", cmd_guard.verdict(bad), bad)


if __name__ == "__main__":
    unittest.main()
