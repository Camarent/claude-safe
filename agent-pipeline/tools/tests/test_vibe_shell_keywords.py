"""Shell keywords in front of a command (`then find . -delete`, `! time -p find . -delete`) do not hide the command word from the vibe bash guard:
argv_of drops the keywords at command position, so every rule that reads the command word sees the real command. A keyword given as an argument stays."""

import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

from pipeline import vibe_git
from pipeline import vibe_guard as vg
from tests.support.tmpdirs import tracked_mkdtemp

KEYWORDS = vibe_git.SHELL_KEYWORDS

# one bare command per guard rule that the guard denies; {outside} is a dir outside the worktree
RULE_CASES = (
    ("recursive grep outside the worktree", "grep -rn x {outside}"),
    ("find action", "find . -name x -delete"),
    ("recursive ls outside", "ls -R {outside}"),
    ("cd out of the worktree", "cd {outside} && cat f"),
    ("git rule", "git push origin main"),
    ("git config through the environment", "GIT_CONFIG_COUNT=1 git status"),
    ("shell -c body", "bash -c 'find . -name x -delete'"),
    ("relative write after a cd", "cd {outside} && sed -i s/a/b/ f"),
    ("unwrapped test run", "pytest -q"),
    ("xargs recursive read", "printf x | xargs grep -rn y {outside}"),
    ("substitution body", "echo $(find . -name x -delete)"),
    ("redirect target write", "echo x > {outside}/f"),
    ("brace-list read", "grep -rh x docs/{{../..,x}}"),
    ("xargs brace-list read", "printf x | xargs grep -rh y docs/{{../..,x}}"),
)


class ArgvOfKeywordsTest(unittest.TestCase):
    def test_keyword_at_command_position_is_dropped(self):
        """argv[0] is the real command behind a keyword, so the rules match it."""
        for kw in KEYWORDS:
            with self.subTest(keyword=kw):
                self.assertEqual(vibe_git.argv_of(f"{kw} find . -delete"), ["find", ".", "-delete"])

    def test_keyword_as_an_argument_stays(self):
        """A keyword after the command word is an argument, not a command position."""
        self.assertEqual(vibe_git.argv_of("echo then find"), ["echo", "then", "find"])

    def test_bang_then_time_then_find_is_the_find_call(self):
        """`time -p` keeps the `-p` out of argv[0]: the wrapper skips its option."""
        self.assertEqual(vibe_git.argv_of("! time -p find . -delete"), ["find", ".", "-delete"])


class ShellKeywordDenyTest(unittest.TestCase):
    def setUp(self):
        self.wt = tracked_mkdtemp(prefix="wt-")
        self.scratch = tracked_mkdtemp(prefix="scratch-")
        self.read = tracked_mkdtemp(prefix="read-")
        self.outside = tracked_mkdtemp(prefix="outside-")
        os.makedirs(os.path.join(self.wt, "docs"))

    def _reason(self, command):
        data = {"tool_name": "file_system.bash", "tool_input": {"command": command}}
        return vg.check(data, self.wt, self.scratch, read=self.read)

    def test_find_delete_behind_each_keyword_is_refused(self):
        """Each keyword in SHELL_KEYWORDS hides nothing: `find -delete` behind it is still refused."""
        self.assertTrue(KEYWORDS, "SHELL_KEYWORDS must not be empty, or the loop below checks nothing")
        for kw in KEYWORDS:
            cmd = f"{kw} find . -name x -delete"
            with self.subTest(keyword=kw):
                self.assertIn("-delete", self._reason(cmd), cmd)

    def test_find_delete_behind_time_and_bang_is_refused(self):
        """`time -p` is a wrapper, not a keyword: its option is skipped and the find action is refused."""
        for cmd in ("time -p find . -delete", "! time -p find . -delete"):
            with self.subTest(command=cmd):
                self.assertIn("-delete", self._reason(cmd), cmd)

    def test_each_rule_behind_a_keyword_gives_the_bare_deny(self):
        """One claim per rule: the keyword form is denied with the same text as the bare form."""
        for rule, template in RULE_CASES:
            bare = template.format(outside=self.outside)
            bare_reason = self._reason(bare)
            self.assertNotEqual(bare_reason, "", f"{rule}: bare form must be denied: {bare}")
            for kw in KEYWORDS:
                cmd = f"{kw} {bare}"
                with self.subTest(rule=rule, keyword=kw):
                    self.assertEqual(self._reason(cmd), bare_reason, cmd)


class ShellKeywordAllowTest(unittest.TestCase):
    def setUp(self):
        self.wt = tracked_mkdtemp(prefix="wt-")
        self.scratch = tracked_mkdtemp(prefix="scratch-")
        self.read = tracked_mkdtemp(prefix="read-")
        with open(os.path.join(self.wt, "f"), "w", encoding="utf-8") as f:
            f.write("x\n")

    def _reason(self, command):
        data = {"tool_name": "file_system.bash", "tool_input": {"command": command}}
        return vg.check(data, self.wt, self.scratch, read=self.read)

    def test_keyword_before_a_read_in_the_worktree_is_allowed(self):
        """A keyword in front of a read inside the worktree stays allowed."""
        for kw in KEYWORDS:
            cmd = f"{kw} cat f"
            with self.subTest(keyword=kw):
                self.assertEqual(self._reason(cmd), "", cmd)

    def test_for_loop_that_only_reads_is_allowed(self):
        """`for` is not a keyword in the list; the loop body after `do` is a read, so the loop is allowed."""
        cmd = "for x in f; do cat $x; done"
        self.assertEqual(self._reason(cmd), "", cmd)
