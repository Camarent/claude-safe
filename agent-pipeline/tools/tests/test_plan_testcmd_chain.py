"""plan_testcmd.check_test_chain: a Test: line that chains commands with && || ; must chain only cs-qrun or read-only parts."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check, plan_check_stage, plan_testcmd

TID = "task-1"  # task id under test; a named constant keeps the asserts free of path-like literals


class T(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.d = os.path.join(td.name, ".work", "s")
        os.makedirs(self.d)

    def task(self, test_line):
        with open(os.path.join(self.d, TID + ".md"), "w", encoding="utf-8") as f:
            f.write(f"Predicted paths: a.py\n{test_line}\n")

    def test_chain_of_two_non_qrun_commands_is_an_error_naming_the_part(self):
        for line in ("Test: python3 -I x.py && python3 -I y.py", "Test: `pytest x; ls`", "Test: `x.sh || make test`"):
            self.task(line)
            got = plan_testcmd.check_test_chain(self.d, TID)
            self.assertEqual(len(got), 1, line)
            self.assertTrue(got[0].startswith("test-chain:"), got[0])
            self.assertIn(TID, got[0])
            self.assertEqual(plan_check.errors_of(got), got)
        self.task("Test: python3 -I x.py && python3 -I y.py")
        self.assertIn("`python3 -I x.py`", plan_testcmd.check_test_chain(self.d, TID)[0])

    def test_unittest_path_under_hidden_claude_dir_names_ptest_form(self):
        # replays docs-redesign task-21: a unittest run on a file under agent-pipeline/tools/tests
        self.task("Test: python3 -I -m unittest agent-pipeline/tools/tests/test_plan_testcmd.py")
        got = plan_testcmd.check_unittest_path(self.d, TID)
        self.assertEqual(len(got), 1, got)
        self.assertIn("scripts/dev.sh ptest test_plan_testcmd.py", got[0])
        self.assertNotIn("scripts/dev.sh test", got[0])

    def test_wired_into_task_file_problems(self):
        self.task("Test: python3 -I x.py && python3 -I y.py")
        e = {"id": TID, "depends": [], "wave": 1}
        probs = plan_check_stage._task_file_problems(self.d, e, [e], self.d, [], None, set())
        self.assertTrue(any("test-chain:" in p for p in probs), probs)

    def test_qrun_chain_passes(self):
        for line in ("Test: cs-qrun -- scripts/dev.sh test && cs-qrun -- scripts/dev.sh check", "Test: cs-qrun -- a && cs-qrun -- b"):
            self.task(line)
            self.assertEqual(plan_testcmd.check_test_chain(self.d, TID), [], line)

    def test_qrun_then_read_only_chain_passes(self):
        self.task("Test: cs-qrun -- a && ls out")
        self.assertEqual(plan_testcmd.check_test_chain(self.d, TID), [])

    def test_separator_inside_quotes_is_not_a_chain(self):
        self.task("Test: cs-qrun -- bash -c 'a && b'")
        self.assertEqual(plan_testcmd.check_test_chain(self.d, TID), [])

    def test_single_command_is_not_checked(self):
        self.task("Test: python3 -I x.py")
        self.assertEqual(plan_testcmd.check_test_chain(self.d, TID), [])

    def test_chain_with_one_bad_part_is_an_error(self):
        self.task("Test: cs-qrun -- a && python3 -I y.py")
        self.assertEqual(len(plan_testcmd.check_test_chain(self.d, TID)), 1)

    def test_read_only_tail_with_redirect_is_an_error(self):
        self.task("Test: cs-qrun -- a && cat x > y")
        got = plan_testcmd.check_test_chain(self.d, TID)
        self.assertEqual(len(got), 1)
        self.assertIn("`cat x > y`", got[0])

    def test_read_only_tail_with_substitution_is_an_error(self):
        self.task("Test: cs-qrun -- a && ls $(b)")
        got = plan_testcmd.check_test_chain(self.d, TID)
        self.assertEqual(len(got), 1)
        self.assertIn("`ls $(b)`", got[0])

    def test_or_or_semicolon_after_qrun_is_an_error(self):
        for line in ("Test: cs-qrun -- a || ls", "Test: cs-qrun -- a ; ls", "Test: cs-qrun -- a || cs-qrun -- b"):
            self.task(line)
            got = plan_testcmd.check_test_chain(self.d, TID)
            self.assertEqual(len(got), 1, line)
            self.assertTrue(got[0].startswith("test-chain:"), got[0])

    def test_second_test_line_with_bad_chain_is_an_error(self):
        with open(os.path.join(self.d, TID + ".md"), "w", encoding="utf-8") as f:
            f.write("Predicted paths: a.py\nTest: cs-qrun -- a\nTest: python3 -I x.py && python3 -I y.py\n")
        got = plan_testcmd.check_test_chain(self.d, TID)
        self.assertEqual(len(got), 1)
        self.assertIn("`python3 -I x.py`", got[0])

    def test_qrun_path_form_and_read_only_path_pass(self):
        # the hook's head forms: `python3 -I qrun.py` and a path to a read-only command (basename), as cmd_guard accepts them
        for line in ("Test: python3 -I qrun.py -- a && ls", "Test: cs-qrun -- a && /bin/ls"):
            self.task(line)
            self.assertEqual(plan_testcmd.check_test_chain(self.d, TID), [], line)

    def test_env_prefix_and_wrapper_are_read_like_the_hook(self):
        # cmd_guard.parse drops VAR=value words and wrappers before it looks at the head; the plan check must agree
        for line in (
            "Test: FOO=1 cs-qrun -- a && ls",
            "Test: cs-qrun -- a && FOO=1 ls out",
            "Test: env FOO=1 cs-qrun -- a && cs-qrun -- b",
            "Test: timeout 5 cs-qrun -- a && time ls",
        ):
            self.task(line)
            self.assertEqual(plan_testcmd.check_test_chain(self.d, TID), [], line)

    def test_empty_head_after_qrun_is_an_error(self):
        # a part that is only an env prefix or a wrapper has no command: the hook denies it, so the plan check must too
        for line in ("Test: cs-qrun -- a && FOO=1", "Test: cs-qrun -- a && env"):
            self.task(line)
            self.assertEqual(len(plan_testcmd.check_test_chain(self.d, TID)), 1, line)

    def test_escaped_quote_does_not_end_the_quoted_text(self):
        # `\"` inside double quotes stays in the quoted text: the `&&` and `|` inside it are not a chain or a bare operator
        self.task('Test: cs-qrun -- bash -c "echo \\"a && b\\""')
        self.assertEqual(plan_testcmd.check_test_chain(self.d, TID), [])

    def test_bare_operator_outside_quotes_is_one_problem(self):
        # each operator testrun cannot run gives one problem, with or without cs-qrun on the line
        for line in (
            "Test: cs-qrun -- a | grep b",
            "Test: python3 -I x.py | grep y",
            "Test: python3 -I x.py || ls",
            "Test: python3 -I x.py; ls",
            "Test: python3 -I x.py & ls",
            "Test: python3 -I x.py < in",
            "Test: python3 -I x.py > out",
            "Test: ! python3 -I x.py",
            "Test: cs-qrun -- a && ! ls",
        ):
            self.task(line)
            got = plan_testcmd.check_test_chain(self.d, TID)
            self.assertEqual(len(got), 1, line)
            self.assertTrue(got[0].startswith("test-chain:"), got[0])
            self.assertIn("bash -c", got[0])

    def test_bare_operator_decoys_give_none(self):
        # quoted operators, escaped `\;` and `&&` between cs-qrun parts are not bare operators
        for line in (
            "Test: cs-qrun -- bash -c 'a | b; ! c > d'",
            'Test: cs-qrun -- scripts/dev.sh pytest -k "a | b"',
            r"Test: find . -name x -exec rm {} \;",
            "Test: cs-qrun -- a && cs-qrun -- b",
            r'Test: cs-qrun -- bash -c "grep -q \"a|b\" f"',
            r'Test: cs-qrun -- python3 -I -c "t=open(\"agent-pipeline/practices/orch-pipeline.md\").read();assert \"orch.py behaviors\" not in t"',
        ):
            self.task(line)
            self.assertEqual(plan_testcmd.check_test_chain(self.d, TID), [], line)
