import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.shellwords import split_commands, starts_command

SAMPLES = [
    "a && b || c | d ; e & f\ng",
    "cmd 2>&1 | tee x &> y; z",
    "a|b||c&&d",
    "x <& 3 >& 4 & y",
    "one\n\ntwo;",
    "",
]
OLD = {  # the separator regex each caller had before the shared helper
    "cmd_guard": (re.compile(r"\|\||\||&&|(?<![<>])&(?!>)|;|\n"), {}),
    "lp_share": (re.compile(r"&&|\|\||;|\n"), {"pipe": False, "amp": False}),
    "plan_check": (re.compile(r"&&|\|\||[;|]"), {"amp": False, "newline": False}),
}


class SplitCommandsTest(unittest.TestCase):
    def test_each_caller_rule(self):
        for name, (old, kw) in OLD.items():
            for s in SAMPLES:
                self.assertEqual(split_commands(s, **kw), old.split(s), (name, s))


class StartsCommandTest(unittest.TestCase):
    def test_matches_old_regex(self):
        old = re.compile(r"(^|[;&|]\s*)(grep|rg|egrep)\s")
        for s in ["grep x f", "ls | grep x", "a && rg y", "a;egrep z", "echo grep x", "grep", "grepx y", "ls\ngrep x", "a 2>&1 | rg q", "a || grep b"]:
            self.assertEqual(starts_command(s, ("grep", "rg", "egrep")), bool(old.search(s)), s)


class BracketTestPositionTest(unittest.TestCase):
    def test_word_bracket_after_argument_opens_no_body(self):
        """`echo [[` is an argument, so the `#` after it is a comment: the `git push` on the next line is its own segment."""
        self.assertEqual(split_commands("echo [[ # '\ngit push origin master"), ["echo [[ # '", "git push origin master"])
        self.assertEqual(split_commands("echo [[ # x ; git push origin master"), ["echo [[ # x ; git push origin master"])

    def test_time_keyword_opens_test_body(self):
        """`time [[` is a test after the `time` keyword: its `#` is a word character and the `;` after `]]` still cuts."""
        self.assertEqual(split_commands("time [[ x # y ]] ; git push origin master"), ["time [[ x # y ]] ", " git push origin master"])
        self.assertEqual(split_commands("time -p [[ x # y ]] ; git push origin master"), ["time -p [[ x # y ]] ", " git push origin master"])

    def test_stray_paren_in_substitution_does_not_mask_later_command(self):
        """The `[[` inside `$(...)` is an argument: the `)` closes the substitution, so the `git push` between the `;` cuts is split."""
        self.assertEqual(
            split_commands('echo "$(echo [[ )" ; git push origin master ; echo ""'),
            ['echo "$(echo [[ )" ', " git push origin master ", ' echo ""'],
        )
        # the `;` sits inside the double quotes that the substitution's `)` does not close: one word, one segment
        self.assertEqual(split_commands('echo "$(echo [[ x ) ; git push origin master"'), ['echo "$(echo [[ x ) ; git push origin master"'])

    def test_command_position_bracket_still_masks_its_hash(self):
        """A `[[` after `&&`, `;` or `if` is a test: its `#` is a word character and the `;` after `]]` still cuts."""
        self.assertEqual(split_commands("a && [[ x # y ]] ; git push"), ["a ", " [[ x # y ]] ", " git push"])
        self.assertEqual(split_commands("if [[ a ]]; then git push; fi"), ["if [[ a ]]", " then git push", " fi"])

    def test_open_bracket_body_at_end_cuts_at_every_separator(self):
        """A command-position `[[` whose `]]` never comes leaves its body open at end of input: the `'` after `#` would mask the newline, so the scan fails closed and the next line is its own segment."""
        self.assertEqual(split_commands("[[ x # '\ngit push origin master # '"), ["[[ x # '", "git push origin master # '"])
        self.assertEqual(split_commands("true && [[ x #\ngit push origin master #"), ["true ", " [[ x #", "git push origin master #"])


if __name__ == "__main__":
    unittest.main()
