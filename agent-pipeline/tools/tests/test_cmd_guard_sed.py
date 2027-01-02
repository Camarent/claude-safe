"""cmd_guard `sed -n`: every print-only script is allowed (addresses N, N,M, $, /re/, N~M, several -e scripts); every edit or write form stays denied."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cmd_guard

SED_DENY = "`sed -n` is allowed only to print lines"


class SedPrintAllowedTest(unittest.TestCase):
    def test_print_addresses_allowed(self):
        for ok in (
            "sed -n '5p' f",  # line N
            "sed -n '1,5p' f",  # range N,M
            "sed -n '3,$p' f",  # to last line
            "sed -n '$p' f",  # last line
            "sed -n '/re/p' f",  # regex address
            "sed -n '/a/,/b/p' f",  # regex range
            "sed -n '0~2p' f",  # step N~M
            "sed -n 'p' f",  # every line
            "sed -n '1p' a b",  # several files
            "ls | sed -n '1,9p'",  # piped
        ):
            self.assertEqual(cmd_guard.verdict(ok), "", ok)

    def test_several_print_scripts_allowed(self):
        for ok in (
            "sed -n -e '1p' -e '5,7p' f",  # several -e print scripts
            "sed -n -e '1p' -e '/x/p' -e '$p' f",  # mixed addresses, one -e each
            "sed -n -e '/a/,/b/p' -e 2p f",  # regex range and a line
            "sed -n '/^ab c/p' f",  # anchor and quoted space in a regex address
            "sed -n --quiet '2p' f",  # long quiet option, print script
        ):
            self.assertEqual(cmd_guard.verdict(ok), "", ok)

    def test_joined_print_commands_allowed(self):
        for ok in (
            "sed -n '1p;5p' f",  # two print commands joined by ;
            "sed -n '10p;20p;30p' docs/configuration.md",  # three line prints, joined by ;
            "sed -n '1,5p;$p;/re/p;0~2p' f",  # every address form in one joined script
            "sed -n '1p\n5p\n$p' f",  # the same joined by newlines
            "sed -n -e '1p;5p' -e '/x/p' f",  # joined script in one -e, print in another
        ):
            self.assertEqual(cmd_guard.verdict(ok), "", ok)


class SedReadFormsTest(unittest.TestCase):
    def test_a_line_count_a_block_and_a_quoted_regex_pass(self):
        for ok in (
            "sed -n '/C1/,+22p' f",  # regex, then N more lines
            "sed -n '1,40p;/sandbox/,+40p' f",
            "sed -n '5,~4p' f",
            "sed -n '/def write_task/,+5p' $W/tests/a.py",  # a variable in the file name only
            'sed -n "/^def cmd_edit_task/,+60p" f',
            'sed -n "/^## Tasks/,$ p" f',  # a space before the command
            "sed -n '/^```json status$/,/^```$/p' f",  # characters the shell leaves alone inside single quotes
            "sed -n '/^```json status$/,/^```$/{/^```/d;p}' f | jq .",  # a block that prints and drops lines
            "sed -n '/^def start(/,/^) ->/p' a.py",
            "sed -n '/def client\\b/,+30p;/def db\\b/,+15p' f",
            "sed -n '/\"scripts\"/,/}/p' package.json",
            "sed -n '/;w x/p' f",  # text of a regex, no command
            "sed -n '/abc/Ip' f",
            "sed -n '1,5{p}' f",
            "\"/usr/local/bin/snip\" run -- sed -n '/a.b/,+3p' f",
        ):
            with self.subTest(ok):
                self.assertEqual(cmd_guard.verdict(ok), "")

    def test_a_write_or_a_run_in_one_of_these_forms_is_refused(self):
        bad = (
            "sed -n '/a/,+3w x' f",
            "sed -n '/a.b/w x' f",
            "sed -n '/a.b/e date' f",
            "sed -n '/a.b/r x' f",
            "sed -n '/a.b/R x' f",
            "sed -n '/a.b/W x' f",
            "sed -n '/a\\/b/w x' f",  # the escaped slash does not end the regex
            "sed -n '/a.b/{w x\n}' f",
            "sed -n '/a.b/{p;w x\n}' f",
            "sed -n '/a.b/{e date\n}' f",
            "sed -n '1{p;e}' f",
            "sed -n '/[/]/;w x/p' f",  # refused whether or not a slash inside brackets ends the regex
            "sed -n '/a.b/p;s/a/b/w x' f",
            "sed -n '/a.b/p' -i f",
            "sed -n -i '/a.b/p' f",
            "sed -ni '/a.b/p' f",
            "sed -n --in-place=.bak '/a.b/,+3p' f",
            "sed -n -f s.sed f",
            'sed -n "/a.b`rm x`/p" f',
            'sed -n "/a.b$(rm x)/p" f',
            'sed -n "/a.$B/p" f',
            "sed -n /a.*b/p f",
            "sed -n '/a.*b/p' $(rm x)",
        )
        wraps = ("{}", "ls; {}", "ls && {}", "env {}", "A=1 {}", "snip run -- {}", '"/usr/local/bin/snip" run -- {}')
        for form in bad:
            for wrap in wraps:
                with self.subTest(wrap.format(form)):
                    self.assertIn(SED_DENY, cmd_guard.verdict(wrap.format(form)))
        for shell in ('bash -c "{}"', 'sh -lc "{}"', 'env bash -c "{}"'):
            for form in (f for f in bad if '"' not in f and "$" not in f and "\\" not in f):
                with self.subTest(shell.format(form)):
                    self.assertIn(SED_DENY, cmd_guard.verdict(shell.format(form)))


class SedEditDeniedTest(unittest.TestCase):
    def test_edit_and_write_forms_denied(self):
        for bad in (
            "sed -n '1w x' f",  # w command
            "sed -n '1,5p;w x' f",  # w after print
            "sed -n -e '1p' -e '2w x' f",  # w in a second -e
            "sed -n '1e date' f",  # e command
            "sed -n '1r x' f",  # r command
            "sed -n '1s/a/b/p' f",  # s command
            "sed -n '1p' -i f",  # -i after the script
            "sed -n -i '1p' f",  # -i before the script
            "sed -n --in-place '1p' f",  # long in-place option
            "sed -n -f s.sed f",  # script file
            "sed -n '1p' -s f",  # other option
            "sed -n '1p # w x' f",  # comment hiding a write
            "sed -n 'w x' f",  # no address
            "sed -n '1,2p ;w x' f",  # space before ; hides a write from a whitespace split
            "sed -n '1p\nw x' f",  # newline-separated write
            "sed -n '1p;2d' f",  # d command joined after a print: denied
            "sed -n '1p;5s/a/b/p' f",  # s command joined after a print: denied
            "sed -n '1p;5p;w x' f",  # write joined after two prints: denied
            "sed -n '1p\n2a x' f",  # append joined by a newline: denied
            "sed -n '1p;' f",  # empty trailing command: denied, not a print command
            "sed -n -e '1p;w x' f",  # write after a print in one -e script
            "sed -n '1p' ; sed -n 'w x' f",  # second sed segment is checked too
            "sed -n '1p' f \"",  # unbalanced quote on a sed call
            "sed -n /$(id)/p f",  # command substitution in a regex address runs before sed
            "sed -n /`id`/p f",  # backtick substitution in a regex address
            "sed -n /a*/p f",  # glob in a regex address expands on disk
            "sed -ne 'w x' f",  # clustered -ne hides the quiet flag and the write
            "sed -n --quiet 'w x' f",  # long quiet option, write script
            "sed -s -n 'w x' f",  # other option before -n
        ):
            self.assertIn(SED_DENY, cmd_guard.verdict(bad), bad)

    def test_sed_without_n_not_checked_here(self):
        # `sed -i` is not opened by the default allowlist; a project's own `sed *` rule decides
        self.assertEqual(cmd_guard.verdict("sed -i 's/a/b/' f"), "")


if __name__ == "__main__":
    unittest.main()
