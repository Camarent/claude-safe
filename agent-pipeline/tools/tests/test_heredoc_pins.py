"""Pins both heredoc strippers: cmd_guard keeps the `<<WORD` opener, lp_share drops the whole heredoc."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cmd_guard
from pipeline import lp_share


class HeredocPinTest(unittest.TestCase):
    def test_guard_keeps_opener(self):
        self.assertEqual(cmd_guard.strip_heredocs("cat <<EOF\ngrep -r x .\nEOF\necho z"), "cat <<EOF\necho z")

    def test_only_a_heredoc_of_the_shell_goes(self):
        for command in (
            "ls '<<X'\na\nX",
            'ls "<<X"\na\nX',
            "ls \\<<X\na\nX",
            "ls # <<X\na\nX",
            "cat <<<X\na\nX",
            "echo $((1<<X))\na\nX",
            "echo $(cat <<X)\na\nX",
            "cat <<X.y\na\nX",
            "cat <<X 'b\na\nX\n'",
            "cat <<X\na",
            "ls 'open <<X\na\nX",
        ):
            with self.subTest(command):
                self.assertEqual(cmd_guard.strip_heredocs(command), command)
        for command, want in (
            ("git commit -m \"$(cat <<'X'\nit's; a \"b\nX\n)\"; ls", "git commit -m \"$(cat <<'X'\n)\"; ls"),
            ("cat <<A <<'B' > f\na\nA\nb\nB\nls", "cat <<A <<'B' > f\nls"),
            ("cat <<X.y > f\na\nX\nX.y\nls", "cat <<X.y > f\nls"),
            ("cat <<-X\n\ta\n\tX\nls", "cat <<-X\nls"),
            ("cat <<X # it's\na\nX\nls", "cat <<X # it's\nls"),
            ("cat <<X\na\nX\ncat <<X\nb\nX", "cat <<X\ncat <<X"),
        ):
            with self.subTest(command):
                self.assertEqual(cmd_guard.strip_heredocs(command), want)

    def test_lp_share_drops_whole_heredoc(self):
        body = "cat <<EOF > f\ngrep -r foo src\nEOF"
        self.assertIsNone(lp_share._bash_kind(body))
        self.assertEqual(lp_share._bash_kind(body + "\ngrep -r foo src"), "grep")
        self.assertEqual(lp_share._bash_kind("cat <<'EOF'\nx\nEOF\ngrep -r foo src"), "grep")
        self.assertEqual(lp_share._bash_kind("cat <<-EOF\n\tx\n\tEOF\ngrep -r foo src"), "grep")

    def test_lp_share_unterminated_stays(self):
        self.assertEqual(lp_share._bash_kind("cat <<EOF\ngrep -r foo src"), "grep")


if __name__ == "__main__":
    unittest.main()
