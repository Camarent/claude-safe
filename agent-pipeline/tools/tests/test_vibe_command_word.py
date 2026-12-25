"""A `$` in the command word (`$cmd f`, `${cmd} f`, `$(echo find) . -delete`) is refused by the vibe bash guard: the shell may run another command than the guard checks.
A `$` anywhere else (an argument, a plain `$NAME/` prefix of the path, an assignment word) stays allowed."""

import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

from pipeline import vibe_brace
from pipeline import vibe_guard as vg
from tests.support.tmpdirs import tracked_mkdtemp


class CommandWordDenyTest(unittest.TestCase):
    def setUp(self):
        self.wt = tracked_mkdtemp(prefix="wt-")
        self.scratch = tracked_mkdtemp(prefix="scratch-")
        self.read = tracked_mkdtemp(prefix="read-")
        with open(os.path.join(self.wt, "f"), "w", encoding="utf-8") as f:
            f.write("x\n")

    def _reason(self, command):
        data = {"tool_name": "file_system.bash", "tool_input": {"command": command}}
        return vg.check(data, self.wt, self.scratch, read=self.read)

    def test_variable_set_then_used_as_command_is_refused(self):
        """A variable set earlier and run as the command word: the guard cannot see the name it runs."""
        cmd = "x=find; $x . -delete"
        self.assertIn("`$x`", self._reason(cmd), cmd)

    def test_variable_behind_then_keyword_is_refused(self):
        """`then` is dropped as a keyword, so the `$` word is the command word and is refused."""
        cmd = "if true; then $c f; fi"
        self.assertIn("`$c`", self._reason(cmd), cmd)

    def test_braced_variable_as_command_is_refused(self):
        """`${cmd}` in the command word is refused the same as `$cmd`."""
        cmd = "${cmd} f"
        self.assertIn("`${cmd}`", self._reason(cmd), cmd)

    def test_substitution_yielding_the_command_word_is_refused(self):
        """A substitution that yields the command word holds a `$` in argv[0]: refused."""
        cmd = "$(echo find) . -delete"
        self.assertIn("holds a `$`", self._reason(cmd), cmd)

    def test_backtick_substitution_yielding_the_command_word_is_refused(self):
        """A backtick substitution that expands to the command word hides the hidden `-delete`: refused."""
        cmd = "`echo find` . -delete"
        self.assertIn("backtick", self._reason(cmd), cmd)

    def test_variable_command_inside_brace_group_is_refused(self):
        """A brace group opener is not the command word: the `$` word after `{` is the command word and is refused."""
        cmd = "{ $x . -delete; }"
        self.assertIn("`$x`", self._reason(cmd), cmd)

    def test_variable_command_inside_subshell_is_refused(self):
        """A subshell opener is not the command word: the `$` word after `(` is refused."""
        cmd = "( $x f )"
        self.assertIn("`$x`", self._reason(cmd), cmd)

    def test_expansion_in_the_directory_part_is_refused(self):
        """A `${...}` form with an operator, a `$(` or a backtick in the directory part can hide a whole command."""
        for cmd in (
            "${x:-/usr/bin/find} . -delete",
            "${x/q/find} . -delete",
            "${x:-/usr/bin/find -delete /tmp/y} .",
            "$(echo /usr)/bin/find . -delete",
            "`echo /usr`/bin/find . -delete",
            "if true; then ${x:-/usr/bin/find} . -delete; fi",
            "ls | xargs ${x:-/usr/bin/rm}",
            "env -S '${x:-/usr/bin/find} . -delete'",
        ):
            with self.subTest(command=cmd):
                self.assertIn("command name", self._reason(cmd), cmd)

    def test_helper_returns_the_deny_text_for_a_dollar_command_word(self):
        """The helper alone: a `$` in the basename of argv[0] gives the deny text, the write_file way out included."""
        reason = vibe_brace._command_word_reason(["$cmd", "f"])
        self.assertIn("write_file", reason)
        self.assertIn("`$cmd`", reason)

    def test_plain_prefix_of_a_variable_assigned_a_command_is_refused(self):
        """`$X/ls` with X set to a command in the same line: the directory part runs the assigned words."""
        cmd = "X='grep -r secret ./ '; $X/ls"
        self.assertIn("`$X/ls`", self._reason(cmd), cmd)

    def test_plain_prefix_of_a_variable_assigned_find_is_refused(self):
        """`$X/ls` with X assigned a `find` call that deletes: a regression that only breaks find-valued assignments is caught here."""
        cmd = "X='find . -delete -name '; $X/ls"
        self.assertIn("`$X/ls`", self._reason(cmd), cmd)

    def test_plain_braced_prefix_of_a_variable_assigned_a_command_is_refused(self):
        """`${X}/ls` with X assigned a command: the braced plain form is refused the same as `$X/ls`."""
        cmd = "X='find . -delete '; ${X}/ls"
        self.assertIn("`${X}/ls`", self._reason(cmd), cmd)

    def test_plain_prefix_split_by_ifs_into_a_command_is_refused(self):
        """`IFS=_` splits the value of X into `find . -delete -name`: the assigned X makes the prefix refused."""
        cmd = "IFS=_; X=find_.._-delete_-name_; $X/ls"
        self.assertIn("`$X/ls`", self._reason(cmd), cmd)

    def test_variable_behind_an_attached_redirect_is_refused(self):
        """`>o` is a redirect word, not the command word: the `$c` after it is the command word."""
        cmd = ">o $c . -delete"
        self.assertIn("`$c`", self._reason(cmd), cmd)

    def test_variable_behind_a_redirect_with_a_fd_is_refused(self):
        """`2>/dev/null` is a redirect word: the `$x` after it is the command word."""
        cmd = "2>/dev/null $x . -delete"
        self.assertIn("`$x`", self._reason(cmd), cmd)

    def test_variable_behind_an_input_redirect_is_refused(self):
        """`<docs` is a redirect word: the `$x` after it is the command word."""
        cmd = "<docs $x f"
        self.assertIn("`$x`", self._reason(cmd), cmd)

    def test_variable_in_a_case_arm_is_refused(self):
        """`a)` is a case pattern, not the command word: the `$c` after it is the command word."""
        cmd = "case a in a) $c . -delete;; esac"
        self.assertIn("`$c`", self._reason(cmd), cmd)

    def test_find_behind_a_redirect_word_is_refused(self):
        """`>/dev/null` is a redirect word: `find` after it is the command word and its `-delete` is checked."""
        cmd = ">/dev/null find . -delete"
        self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_find_behind_an_append_assignment_is_refused(self):
        """`x+=1` is an assignment word: `find` after it is the command word and its `-delete` is checked."""
        cmd = "x+=1 find . -delete"
        self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_find_behind_an_array_assignment_is_refused(self):
        """`a[0]=1` is an assignment word: `find` after it is the command word and its `-delete` is checked."""
        cmd = "a[0]=1 find . -delete"
        self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_find_behind_an_append_assignment_in_an_if_is_refused(self):
        """`then` and `x+=1` are dropped: `find` is the command word inside the if body and its `-delete` is checked."""
        cmd = "if true; then x+=1 find . -delete; fi"
        self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_variable_as_xargs_command_is_refused(self):
        """`$x xargs cat`: the `$x` word runs the command, xargs is an argument of it."""
        cmd = "$x xargs cat"
        self.assertIn("`$x`", self._reason(cmd), cmd)

    def test_variable_before_xargs_with_a_find_is_refused(self):
        """`$x . -delete -name xargs cat`: the `$x` word is the command word, xargs after it does not hide it."""
        cmd = "$x . -delete -name xargs cat"
        self.assertIn("`$x`", self._reason(cmd), cmd)

    def test_variable_behind_a_brace_group_and_env_is_refused(self):
        """`{ env $x . -delete; }`: the group opener is dropped and env is a wrapper, so `$x` is the command word."""
        cmd = "{ env $x . -delete; }"
        self.assertIn("`$x`", self._reason(cmd), cmd)

    def test_variable_behind_a_subshell_and_time_is_refused(self):
        """`( time $x . -delete )`: the subshell opener is dropped, time is a wrapper, so `$x` is the command word."""
        cmd = "( time $x . -delete )"
        self.assertIn("`$x`", self._reason(cmd), cmd)

    def test_variable_behind_a_brace_group_and_nice_is_refused(self):
        """`{ nice $x f; }`: the group opener is dropped and nice is a wrapper, so `$x` is the command word."""
        cmd = "{ nice $x f; }"
        self.assertIn("`$x`", self._reason(cmd), cmd)


class CommandWordAllowTest(unittest.TestCase):
    def setUp(self):
        self.wt = tracked_mkdtemp(prefix="wt-")
        self.scratch = tracked_mkdtemp(prefix="scratch-")
        self.read = tracked_mkdtemp(prefix="read-")
        with open(os.path.join(self.wt, "f"), "w", encoding="utf-8") as f:
            f.write("x\n")

    def _reason(self, command):
        data = {"tool_name": "file_system.bash", "tool_input": {"command": command}}
        return vg.check(data, self.wt, self.scratch, read=self.read)

    def test_dollar_only_in_the_directory_part_is_allowed(self):
        """`$D/cat` runs `cat` from a directory the shell expands: the basename is the command name."""
        cmd = "$D/cat f"
        self.assertEqual(self._reason(cmd), "", cmd)

    def test_plain_braced_variable_in_the_directory_part_is_allowed(self):
        """`${D}/cat` is `$D/cat`: a plain variable prefix, the command name is literal."""
        cmd = "${D}/cat f"
        self.assertEqual(self._reason(cmd), "", cmd)

    def test_echo_of_a_variable_is_allowed(self):
        """A variable as an argument of echo, plain and braced."""
        for cmd in ("echo $x", "echo ${x}"):
            with self.subTest(command=cmd):
                self.assertEqual(self._reason(cmd), "", cmd)

    def test_variable_assigned_from_a_substitution_is_allowed(self):
        """An assignment word is not the command word: the substitution body is read as its own command."""
        cmd = "x=$(cat f)"
        self.assertEqual(self._reason(cmd), "", cmd)

    def test_append_assignment_with_a_variable_value_is_allowed(self):
        """`x+=$y` is an assignment, so the `$` in its value is not in the command word."""
        cmd = "x+=$y; echo $x"
        self.assertEqual(self._reason(cmd), "", cmd)

    def test_array_element_assignment_with_a_variable_value_is_allowed(self):
        """`a[0]=$x` is an assignment word, not a command name."""
        cmd = "a[0]=$x; echo ok"
        self.assertEqual(self._reason(cmd), "", cmd)

    def test_single_quoted_dollar_in_a_grep_pattern_is_allowed(self):
        """A `$` in single quotes is a literal pattern, not an expansion."""
        cmd = "grep '$x' f"
        self.assertEqual(self._reason(cmd), "", cmd)

    def test_arithmetic_expansion_as_an_argument_is_allowed(self):
        """`$((...))` is an argument of echo, so the command word is echo."""
        cmd = "echo $((1+2))"
        self.assertEqual(self._reason(cmd), "", cmd)

    def test_double_bracket_test_of_a_variable_is_allowed(self):
        """`[[ $x == y ]]`: the command word is `[[`, the variable is its operand."""
        cmd = "[[ $x == y ]]"
        self.assertEqual(self._reason(cmd), "", cmd)


if __name__ == "__main__":
    unittest.main()
