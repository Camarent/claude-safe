"""plan_testcmd: a Test: line with bare pytest warns when the project names another test command."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check, plan_check_stage, plan_testcmd

WRAPPED = "uv run --frozen pytest -q"
TID = "task-1"  # task id under test; a named constant keeps the asserts free of path-like literals


class T(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.ws = td.name
        self.d = os.path.join(self.ws, ".work", "s")
        os.makedirs(self.d)

    def cfg(self, **kw):
        with open(os.path.join(self.ws, "pipeline.json"), "w", encoding="utf-8") as f:
            json.dump(kw, f)

    def task(self, test_line):
        with open(os.path.join(self.d, "task-1.md"), "w", encoding="utf-8") as f:
            f.write(f"Predicted paths: a.py\n{test_line}\n")

    def check(self):
        return plan_testcmd.check_bare_test_runner(self.d, TID, self.ws, probe=lambda: True)  # injected probe: no python spawn

    def test_bare_pytest_is_an_error_with_setting_hint(self):
        self.cfg(test_command_hint="make test")
        self.task("Test: pytest tests/core/x.py")
        got = self.check()
        self.assertTrue(got and got[0].startswith("testcmd:") and "make test" in got[0])
        self.assertEqual(plan_check.errors_of(got), got)

    def test_python_dash_m_pytest_is_one_problem(self):
        self.cfg(test_command_hint="make test")
        self.task("Test: `python3 -m pytest -q tests/x.py`")
        self.assertEqual(len(self.check()), 1)

    def test_hint_derived_from_a_wrapped_gate(self):
        self.cfg(gates=[{"name": "t", "cmd": WRAPPED}])
        self.task("Test: pytest tests/x.py")
        self.assertIn(WRAPPED, self.check()[0])

    def test_bare_pytest_without_uv_run_is_an_error_even_when_pytest_imports(self):
        # docs-cleanup-2 tasks 7-9: `python3 -m pytest x.py` passed the probe and was not flagged
        self.cfg()
        self.task("Test: python3 -m pytest tests/x.py")
        got = self.check()
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith("testrunner:"))
        self.assertIn("uv run --with pytest python -m pytest", got[0])

    def test_uv_run_wrapped_python_dash_m_pytest_passes_even_without_a_hint(self):
        self.cfg()
        self.task("Test: uv run --with pytest python -m pytest tests/x.py")
        self.assertEqual(self.check(), [])

    def test_no_warning_without_a_test_line_or_with_the_named_command(self):
        self.cfg(gates=[{"name": "t", "cmd": "pytest -q"}])
        self.task("Test: uv run --frozen pytest tests/x.py")
        self.assertEqual(self.check(), [])
        self.cfg(test_command_hint="make test")
        self.task("Test: make test")
        self.assertEqual(self.check(), [])
        self.task("Goal: no test line")
        self.assertEqual(self.check(), [])

    def tasks_md(self, test_line):
        self.task(test_line)
        with open(os.path.join(self.d, "TASKS.md"), "w", encoding="utf-8") as f:
            f.write("## Tasks\n- [ ] task-1 one - owner: haiku - review: wave W1, haiku\n\n## Graph\nwave 1: task-1\n")

    def ban(self, *bans):
        self.cfg(test_ban=list(bans))

    def test_banned_test_part_is_an_error_naming_the_use(self):
        self.ban({"pattern": "^pytest", "use": "scripts/dev.sh test"})
        self.tasks_md("Test: cs-qrun -- pytest x")
        _, probs = plan_check_stage.check_stage(self.d, repo=self.ws)
        got = [p for p in probs if p.startswith("testban:")]
        self.assertEqual(len(got), 1)
        self.assertIn(TID, got[0])
        self.assertIn("scripts/dev.sh test", got[0])
        self.assertIn(got[0], plan_check.errors_of(probs))

    def test_banned_pattern_reaches_a_bare_command(self):
        self.ban({"pattern": "^pytest", "use": "scripts/dev.sh test"})
        self.task("Test: pytest tests/x.py")
        self.assertTrue(plan_testcmd.check_test_ban(self.d, TID, self.ws)[0].startswith("testban:"))

    def test_banned_pattern_on_a_second_test_line_is_found(self):
        self.ban({"pattern": "^pytest", "use": "scripts/dev.sh test"})
        self.task("Test: cs-qrun -- scripts/dev.sh test\nTest: pytest tests/x.py")
        got = plan_testcmd.check_test_ban(self.d, TID, self.ws)
        self.assertEqual(len(got), 1)
        self.assertIn("pytest tests/x.py", got[0])

    def test_decoys_no_error(self):
        self.ban({"pattern": "^pytest", "use": "scripts/dev.sh test"})
        self.task("Test: cs-qrun -- scripts/dev.sh test")
        self.assertEqual(plan_testcmd.check_test_ban(self.d, TID, self.ws), [])
        self.cfg()
        self.task("Test: cs-qrun -- pytest x")
        self.assertEqual(plan_testcmd.check_test_ban(self.d, TID, self.ws), [])

    def test_malformed_test_ban_is_ignored(self):
        self.task("Test: cs-qrun -- pytest x")
        for raw in ("pytest", [7, "pytest"], [{"pattern": "^pytest"}], [{"pattern": "([", "use": "x"}]):
            self.cfg(test_ban=raw)
            self.assertEqual(plan_testcmd.check_test_ban(self.d, TID, self.ws), [])
        self.ban({"pattern": "([", "use": "x"}, {"pattern": "^pytest", "use": "scripts/dev.sh test"})
        self.assertEqual(len(plan_testcmd.check_test_ban(self.d, TID, self.ws)), 1)

    def test_qrun_shell_operator_after_dashes_is_an_error(self):
        for line in ("Test: cs-qrun -- ! grep -q x f", "Test: cs-qrun -- && ls out", "Test: `cs-qrun -- | cat`"):
            self.task(line)
            got = plan_testcmd.check_qrun_operator(self.d, TID)
            self.assertEqual(len(got), 1, line)
            self.assertTrue(got[0].startswith("qrun-op:"))
            self.assertIn("bash -c", got[0])
            self.assertEqual(plan_check.errors_of(got), got)

    def test_qrun_decoys_no_error(self):
        for line in ("Test: cs-qrun -- scripts/dev.sh test x.py", 'Test: cs-qrun -- bash -c "! grep -q x f"'):
            self.task(line)
            self.assertEqual(plan_testcmd.check_qrun_operator(self.d, TID), [], line)

    def test_qrun_operator_reported_once_per_task(self):
        self.task("Test: cs-qrun -- ! grep x f && cs-qrun -- ! grep y g")
        self.assertEqual(len(plan_testcmd.check_qrun_operator(self.d, TID)), 1)

    def test_trailing_hash_comment_on_test_line_is_an_error(self):
        for line in ("Test: grep -q x f # note", "Test: `cs-qrun -- scripts/dev.sh test x.py # note`"):
            self.task(line)
            got = plan_testcmd.check_test_comment(self.d, TID)
            self.assertEqual(len(got), 1, line)
            self.assertTrue(got[0].startswith("test-comment:"), got[0])
            self.assertEqual(plan_check.errors_of(got), got)
        self.task("Test: grep -q x f # note")
        self.assertEqual(len(plan_testcmd.check_test_comment(self.d, TID)), 1)

    def test_hash_inside_quotes_or_word_is_no_comment(self):
        for line in ('Test: grep -q "a #b" f', "Test: grep -q foo#bar f", "Test: grep -q '# x' f", 'Test: grep -q "x # y" f'):
            self.task(line)
            self.assertEqual(plan_testcmd.check_test_comment(self.d, TID), [], line)

    def test_wired_into_task_file_problems(self):
        self.task("Test: grep -q x f # note")
        e = {"id": TID, "depends": [], "wave": 1}
        probs = plan_check_stage._task_file_problems(self.d, e, [e], self.d, [], None, set())
        self.assertTrue(any("test-comment:" in p for p in probs), probs)

    def test_bare_pytest_is_an_error_even_with_other_bans(self):
        self.cfg(test_command_hint="make test", test_ban=[{"pattern": "^nomatch$", "use": "x"}])
        self.task("Test: pytest tests/x.py")
        got = plan_testcmd.check_bare_test_runner(self.d, TID, self.ws)
        self.assertTrue(got[0].startswith("testcmd:"))
        self.assertEqual(plan_check.errors_of(got), got)

    def test_project_test_line_is_no_error(self):
        self.cfg(test_command_hint="make test")
        self.task("Test: make test")
        self.assertEqual(plan_check.errors_of(plan_testcmd.check_bare_test_runner(self.d, TID, self.ws)), [])

    def test_one_part_test_line_is_not_judged_as_a_chain(self):
        self.task("Test: python3 -I check.py")  # one part, no `&&`: the chain rule does not judge it
        self.assertEqual(plan_testcmd.check_test_chain(self.d, TID), [])

    def test_two_part_chain_with_a_bad_link_is_judged(self):
        self.task("Test: cs-qrun -- scripts/dev.sh test x && python3 -I y.py")  # the second part is neither cs-qrun nor read-only
        got = plan_testcmd.check_test_chain(self.d, TID)
        self.assertEqual(len(got), 1, got)
        self.assertTrue(got[0].startswith(plan_testcmd.CHAIN_PREFIX), got)


if __name__ == "__main__":
    unittest.main()
