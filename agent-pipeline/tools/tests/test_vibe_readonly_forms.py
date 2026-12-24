"""Read-only cd and recursive-read forms of the vibe bash guard: a cd into a read dir when the whole command only reads, a leading cd that
carries the directory on, a non-cd segment after a pipe or `||` that keeps the worktree dir, and the find and egrep/fgrep words. Every write, redirect
or find action next to such a cd stays refused, and so does a cd or operand that leaves the worktree and the read dirs."""

import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

from pipeline import vibe_guard as vg
from pipeline.configuration import TOOLS_DIR
from tests.support.tmpdirs import tracked_mkdtemp


class ReadOnlyFormsTest(unittest.TestCase):
    def setUp(self):
        self.wt = tracked_mkdtemp(prefix="wt-")
        self.scratch = tracked_mkdtemp(prefix="scratch-")
        self.read = tracked_mkdtemp(prefix="read-")
        self.outside = tracked_mkdtemp(prefix="outside-")
        self.sub = os.path.join(self.wt, "sub")
        os.makedirs(os.path.join(self.sub, "d"))
        os.makedirs(os.path.join(self.read, "pkg"))

    def _reason(self, command):
        data = {"tool_name": "file_system.bash", "tool_input": {"command": command}}
        return vg.check(data, self.wt, self.scratch, read=self.read)

    # C1: a non-cd segment after a pipe or `||` keeps the known directory

    def test_grep_after_a_pipe_with_no_cd_is_allowed(self):
        cmd = "cat a | grep -rn x d"
        self.assertEqual(self._reason(cmd), "", cmd)

    def test_grep_after_or_with_a_leading_cd_is_allowed(self):
        cmd = f"cd {self.sub} && grep -n x f 2>/dev/null || grep -rn x d"
        self.assertEqual(self._reason(cmd), "", cmd)

    def test_grep_after_a_pipe_with_a_leading_cd_is_allowed(self):
        cmd = f"cd {self.sub} && cat a | grep -rn x d"
        self.assertEqual(self._reason(cmd), "", cmd)

    def test_decoy_non_leading_cd_keeps_the_grep_directory_unknown(self):
        cmd = "false && cd sub && x || grep -rn y .."
        self.assertIn("recursive", self._reason(cmd), cmd)

    # C2: a cd into a read dir is allowed when the whole command only reads

    def test_cd_into_a_read_dir_then_a_read_is_allowed(self):
        cmd = f"cd {self.read} && cat f"
        self.assertEqual(self._reason(cmd), "", cmd)

    # C3: a leading cd carries the read dir on to a recursive read

    def test_cd_into_a_read_dir_then_a_recursive_grep_is_allowed(self):
        cmd = f"cd {self.read} && grep -rn x ."
        self.assertEqual(self._reason(cmd), "", cmd)

    def test_a_non_leading_cd_into_a_read_dir_gives_no_known_directory(self):
        cmd = f"cat f && cd {self.read} && grep -rn x ."
        self.assertIn("recursive", self._reason(cmd), cmd)

    # C4: find and egrep/fgrep read-only, find with an action refused

    def test_cd_into_a_read_dir_then_find_without_an_action_is_allowed(self):
        cmd = f"cd {self.read} && find . -name x"
        self.assertEqual(self._reason(cmd), "", cmd)

    def test_cd_into_a_read_dir_then_find_with_delete_is_refused(self):
        cmd = f"cd {self.read} && find . -name x -delete"
        self.assertIn("-delete", self._reason(cmd), cmd)

    def test_cd_into_a_read_dir_then_find_with_exec_is_refused(self):
        cmd = f"cd {self.read} && find . -name x -exec cat +"
        self.assertIn("-exec", self._reason(cmd), cmd)

    # C5: refused cases, each its own test

    def test_cd_to_the_worktree_parent_is_refused(self):
        cmd = f"cd {os.path.dirname(self.wt)} && cat f"
        self.assertIn("worktree", self._reason(cmd), cmd)

    def test_cd_to_a_system_dir_then_a_read_is_refused(self):
        cmd = "cd /etc && cat hosts"
        self.assertIn("worktree", self._reason(cmd), cmd)

    def test_cd_into_a_read_dir_then_a_relative_rm_is_refused(self):
        cmd = f"cd {self.read} && rm f"
        self.assertIn("worktree", self._reason(cmd), cmd)

    def test_cd_into_a_read_dir_then_an_absolute_rm_is_refused(self):
        cmd = f"cd {self.read} && rm {self.read}/f"
        self.assertIn("worktree", self._reason(cmd), cmd)

    def test_cd_into_a_read_dir_then_an_absolute_touch_is_refused(self):
        cmd = f"cd {self.read} && touch {self.read}/f"
        self.assertIn("worktree", self._reason(cmd), cmd)

    def test_cd_into_a_read_dir_then_an_absolute_sed_in_place_is_refused(self):
        cmd = f"cd {self.read} && sed -i s/a/b/ {self.read}/f"
        self.assertIn("worktree", self._reason(cmd), cmd)

    def test_cd_into_a_read_dir_then_a_relative_tee_is_refused(self):
        cmd = f"cd {self.read} && tee f"
        self.assertIn("worktree", self._reason(cmd), cmd)

    def test_cd_into_a_read_dir_then_a_relative_redirect_is_refused(self):
        cmd = f"cd {self.read} && echo x > f"
        self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_cd_into_a_read_dir_then_an_absolute_redirect_is_refused(self):
        cmd = f"cd {self.read} && echo x > {self.read}/f"
        self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_cd_into_a_read_dir_then_a_recursive_grep_over_an_outside_path_is_refused(self):
        cmd = f"cd {self.read} && grep -rn x {self.outside}"
        self.assertIn("recursive", self._reason(cmd), cmd)

    def test_cd_into_a_read_dir_then_a_recursive_grep_climbing_out_is_refused(self):
        cmd = f"cd {self.read} && grep -rn x ../.."
        self.assertIn("recursive", self._reason(cmd), cmd)

    # C6: xargs after a pipe or `||` reads its words from stdin, so the directory is unknown after the pipe

    def test_xargs_find_after_a_pipe_is_refused(self):
        cmd = f"echo -delete | xargs find {TOOLS_DIR}"
        self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_xargs_find_after_a_pipe_in_the_worktree_is_refused(self):
        cmd = "echo -delete | xargs find d"
        self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_xargs_find_after_a_pipe_with_a_leading_cd_is_refused(self):
        cmd = f"cd {TOOLS_DIR} && printf -- -delete | xargs find ."
        self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_xargs_grep_after_a_pipe_is_refused(self):
        cmd = "echo /etc | xargs grep -rn needle d"
        self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_xargs_find_behind_env_after_a_pipe_is_refused(self):
        cmd = "echo -delete | env xargs find ."
        self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_xargs_find_behind_nice_after_a_pipe_is_refused(self):
        cmd = "echo -delete | nice xargs find ."
        self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_xargs_find_behind_sudo_after_a_pipe_is_refused(self):
        cmd = "echo -delete | sudo xargs find ."
        self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_find_with_a_brace_list_in_another_call_of_the_command_is_allowed(self):
        cmd = "ls {a,b} && find . -name x"
        self.assertEqual(self._reason(cmd), "", cmd)

    # C7: a find call whose words hold a shell expansion or a brace list may hide its action word

    def test_find_with_a_quoted_dollar_word_standing_for_delete_is_refused(self):
        cmd = f"cd {TOOLS_DIR} && find . -name x $'-delete'"
        self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_find_with_a_parameter_default_standing_for_delete_is_refused(self):
        cmd = f"find {TOOLS_DIR} -name x ${{Z:--delete}}"
        self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_find_with_a_brace_list_holding_delete_is_refused(self):
        cmd = "find . -name x {-delete,-print}"
        self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_find_with_an_unquoted_glob_standing_for_delete_is_refused(self):
        open(os.path.join(self.wt, "-delete"), "w").close()
        for cmd in (f"find {TOOLS_DIR} -name x -d*", "find . -name x -d?lete"):
            with self.subTest(cmd=cmd):
                self.assertIn("may hide", self._reason(cmd))

    def test_find_with_a_word_quoted_once_and_unquoted_as_a_glob_is_refused(self):
        open(os.path.join(self.wt, "-delete"), "w").close()
        cmd = "find . -name '-d*' -d*"
        self.assertIn("may hide", self._reason(cmd), cmd)

    def test_find_with_a_partly_quoted_or_bracket_glob_is_refused(self):
        open(os.path.join(self.wt, "-delete"), "w").close()
        for cmd in (
            "find . -name x '-d'*",
            'find . -name x "-d"?lete',
            "find . -name x '-'[d]elete",
            "find . -name x '-d'*''",
            "find . -name x -[d]elete",
            "find . -name x '-d'* # it's",
            'find . -name x "-d"?lete # it\'s',
            "find . -name x '-'[d]elete # it's",
        ):
            with self.subTest(cmd=cmd):
                self.assertIn("may hide", self._reason(cmd))

    def test_xargs_find_with_a_quoted_glob_name_is_not_refused_as_unquoted(self):
        cmd = "echo a | xargs -I{} find . -name '*.md' {}"
        self.assertNotIn("unquoted glob", self._reason(cmd), cmd)

    def test_find_glob_refusal_says_to_quote_the_pattern(self):
        self.assertIn("Quote a pattern", self._reason("find . -name *.md"))

    def test_find_with_a_quoted_glob_name_is_allowed(self):
        cmd = f"find {self.wt} -name '*.md'"
        self.assertEqual(self._reason(cmd), "", cmd)

    def test_find_with_an_escaped_glob_name_is_allowed(self):
        cmd = f"find {self.wt} -name \\*.md"
        self.assertEqual(self._reason(cmd), "", cmd)

    # C8: a grep after a pipe with a relative or outside operand stays refused

    def test_grep_after_a_pipe_with_a_climbing_operand_is_refused(self):
        cmd = "cat a | grep -rn x .."
        self.assertIn("recursive", self._reason(cmd), cmd)

    def test_grep_after_a_pipe_with_a_leading_cd_and_an_outside_operand_is_refused(self):
        cmd = f"cd {self.sub} && cat a | grep -rn x /etc"
        self.assertIn("recursive", self._reason(cmd), cmd)

    # C9: a find named by a path, a backslash or quotes, or behind a quoted separator, keeps its brace list in view

    def test_find_brace_list_is_seen_however_find_is_named_or_the_command_is_cut(self):
        for cmd in (
            "/usr/bin/find . ! -name 'a' {-delete,-print}",
            "find . ! -name 'a|b' {-delete,-print}",
            "find . -name 'a;b' {-delete,-print}",
            "\\find . -name x {-delete,-print}",
            "'find' . -name x {-delete,-print}",
            "find . -name x \\\n {-delete,-print}",
            "find . 2>&1 {-delete,-print}",
            "find . -name x {-delete,'a b'}",
            "/usr/bin/find . -name '{a,b}'",
        ):
            with self.subTest(cmd=cmd):
                self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_a_find_brace_refusal_names_the_brace_list(self):
        self.assertIn("brace list", self._reason("/usr/bin/find . {-delete,-print}"))

    # C10: xargs feeding a find or a recursive grep is refused inside a group, a compound command or a shell -c string

    def test_xargs_tree_read_is_refused_wherever_it_appears(self):
        for cmd in (
            "echo -delete | { xargs find .; }",
            "echo -delete | { true; xargs find .; }",
            "echo -delete | (true; xargs find .)",
            "echo -delete | if true; then xargs find .; fi",
            "echo -delete | sh -c 'xargs find .'",
            "echo x | while read a; do xargs find .; done",
            "echo /etc | { xargs grep -rn x d; }",
            "echo -delete | xargs -I{} find . {}",
            "echo -delete | xargs -I {} find . {}",
        ):
            with self.subTest(cmd=cmd):
                self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_xargs_as_a_search_word_or_before_a_plain_grep_is_allowed(self):
        for cmd in ("grep -rn xargs d", "echo a | xargs grep -n x"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self._reason(cmd), "", cmd)

    # a bare backtick substitution can expand into an action word or an outside path

    def test_a_backtick_word_in_find_is_refused(self):
        for cmd in (
            "find . -name '*.py' `echo -delete`",
            "find d -name x `echo -delete`",
            "find `echo ..`/.. -name x",
            'find . "`echo -delete`"',
            'find . "`echo -delete | cat`"',
            "find . `echo -delete; true`",
        ):
            with self.subTest(cmd=cmd):
                self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_a_backtick_path_operand_of_a_recursive_read_is_refused(self):
        for cmd in ("ls -R `echo ..`/..", "grep -rn x `echo ..`/.."):
            with self.subTest(cmd=cmd):
                self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_a_backtick_away_from_a_tree_read_is_allowed(self):
        for cmd in ("echo `date`", "find . -name x && echo `date`", "grep -rn '`x`' .", "find . -name '*.md'"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self._reason(cmd), "", cmd)

    # a substitution runs its body as a command, also inside double quotes

    def test_a_find_action_inside_a_substitution_is_refused(self):
        for cmd in (
            'echo "`find . -delete`"',
            'echo "$(find . -delete)"',
            'echo "x `find . -name x -delete`"',
            'echo "it\'s $(find . -delete)"',
            'x="$(find . -delete)"',
            'echo "${x:-$(find . -delete)}"',
            'echo "$(echo "$(find . -delete)")"',
            'echo "`echo \\`find . -delete\\``"',
            "echo `echo \\`find . -delete\\``",
            'echo "$(case x in *) find . -delete;; esac)"',
            'echo "$(find . -delete',
        ):
            with self.subTest(cmd=cmd):
                self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_the_other_rules_apply_inside_a_double_quoted_substitution(self):
        for cmd in ('echo "$(git push)"', 'echo "`git push`"', 'echo "$(grep -rn x /etc)"'):
            with self.subTest(cmd=cmd):
                self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_a_literal_or_harmless_substitution_is_allowed(self):
        for cmd in (
            "echo '`find . -delete`'",
            "echo '$(find . -delete)'",
            'echo "\\$(find . -delete)"',
            'echo "\\`find . -delete\\`"',
            'echo "(find . -delete)"',
            'echo "$(date)" "`date`" "$((1 + 2))"',
            'echo "$(find . -name x)"',
        ):
            with self.subTest(cmd=cmd):
                self.assertEqual(self._reason(cmd), "", cmd)


if __name__ == "__main__":
    unittest.main()
