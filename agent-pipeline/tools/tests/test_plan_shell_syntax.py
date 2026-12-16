"""plan.py shell syntax: shell_syntax_problem on done_when and Test commands (parse only, no run)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_shell_syntax


class ShellSyntax(unittest.TestCase):
    def test_empty_quoted_loop_and_stray_slash_rejected(self):
        cmd = 'for f in ""; do echo "$f"; done; cp a // b'
        self.assertIsNotNone(plan_shell_syntax.shell_syntax_problem(cmd))

    def test_empty_quoted_loop_word_rejected(self):
        problem = plan_shell_syntax.shell_syntax_problem('for f in ""; do echo "$f"; done')
        if problem is None:
            self.fail("expected a shell syntax problem, got None")
        self.assertIn("empty quoted word", problem)

    def test_stray_double_slash_rejected(self):
        problem = plan_shell_syntax.shell_syntax_problem("cp a // b")
        if problem is None:
            self.fail("expected a shell syntax problem, got None")
        self.assertIn("stray", problem)

    def test_plain_loop_accepted(self):
        self.assertIsNone(plan_shell_syntax.shell_syntax_problem("for f in one two; do echo $f; done"))

    def test_quoted_double_slash_accepted(self):
        self.assertIsNone(plan_shell_syntax.shell_syntax_problem('grep "a//b" notes.txt'))

    def test_unterminated_quote_rejected(self):
        problem = plan_shell_syntax.shell_syntax_problem('echo "unterminated')
        if problem is None:
            self.fail("expected a shell syntax problem, got None")
        self.assertIn("does not parse", problem)


if __name__ == "__main__":
    unittest.main()
