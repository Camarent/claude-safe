"""Test-line rules of the plan check: unittest path (C1), opt-in timing guards (C2), grep -q without -i on an Outputs file (C3), research task with a Test line (C4). Each rule has a failing case and a decoy that must pass."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check, plan_check_stage, plan_problem, plan_research, plan_testcmd

TID = "task-1"  # task id under test; a named constant keeps the asserts free of path-like literals
OUT = "docs/notes.md"  # the Outputs path of the research and grep tasks
TIMING_FILE = "test_slow.py"  # a test file that holds an opt-in timing test
PLAIN_FILE = "test_fast.py"  # a test file that always runs


class TestLineRules(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.repo = td.name
        self.d = os.path.join(self.repo, ".work", "s")
        os.makedirs(self.d)
        os.makedirs(os.path.join(self.repo, "tests"))
        self.write_repo(os.path.join("tests", TIMING_FILE), "from support.timing import timing_sensitive\n\n@timing_sensitive\ndef test_boot():\n    pass\n")
        self.write_repo(os.path.join("tests", PLAIN_FILE), "def test_plain():\n    pass\n")

    def write_repo(self, rel, text):
        with open(os.path.join(self.repo, rel), "w", encoding="utf-8") as f:
            f.write(text)

    def task(self, *lines):
        with open(os.path.join(self.d, TID + ".md"), "w", encoding="utf-8") as f:
            f.write("Predicted paths: a.py\n" + "\n".join(lines) + "\n")

    # C1: a Test: line that runs python3 -m unittest on a file is an error; discover and pytest are not.

    def test_unittest_file_path_is_an_error_naming_the_runner(self):
        for line in ("Test: python3 -m unittest test_x.py", "Test: python3 -m unittest -v tests/test_x.py"):
            self.task(line)
            got = plan_testcmd.check_unittest_path(self.d, TID)
            self.assertEqual(len(got), 1, line)
            self.assertTrue(got[0].startswith(plan_testcmd.UNITTEST_PATH_PREFIX), got[0])
            self.assertIn(plan_testcmd.UNITTEST_PATH_USE.format(name="test_x.py"), got[0])
            self.assertEqual(plan_check.errors_of(got), got)

    def test_unittest_decoys_pass(self):
        for line in ("Test: python3 -m unittest discover -s tests", "Test: scripts/dev.sh test test_x.py", "Test: python3 -m pytest test_x.py"):
            self.task(line)
            self.assertEqual(plan_testcmd.check_unittest_path(self.d, TID), [], line)

    # C2: a Test: line that names a file with opt-in timing guards is an error; a plain test file passes.

    def test_timing_guard_file_named_by_test_line_is_an_error(self):
        self.task(f"Test: scripts/dev.sh test {TIMING_FILE}")
        got = plan_testcmd.check_timing_guard(self.d, TID, self.repo)
        self.assertEqual(len(got), 1, got)
        self.assertTrue(got[0].startswith(plan_testcmd.TIMING_GUARD_PREFIX), got[0])
        self.assertIn(TIMING_FILE, got[0])
        self.assertEqual(plan_check.errors_of(got), got)

    def test_plain_test_file_passes(self):
        self.task(f"Test: scripts/dev.sh test {PLAIN_FILE}")
        self.assertEqual(plan_testcmd.check_timing_guard(self.d, TID, self.repo), [])

    def test_timing_guard_wired_into_task_file_problems(self):
        self.task(f"Test: scripts/dev.sh test {TIMING_FILE}")
        e = {"id": TID, "depends": [], "wave": 1}
        probs = plan_check_stage._task_file_problems(self.d, e, [e], self.repo, [], None, set())
        self.assertTrue(any(p.startswith(plan_testcmd.TIMING_GUARD_PREFIX) for p in probs), probs)

    # C3: grep -q without -i on one of the task's own Outputs files is a warning; with -i, or on another file, it passes.

    def test_grep_q_without_i_on_outputs_file_is_a_warning(self):
        for line in (f"Test: grep -q needle {OUT}", f"Test: cs-qrun -- grep --quiet needle {OUT}"):
            self.task(f"Outputs: {OUT}", line)
            got = plan_testcmd.check_grep_case(self.d, TID)
            self.assertEqual(len(got), 1, line)
            self.assertTrue(got[0].startswith(plan_testcmd.GREP_CASE_PREFIX), got[0])
            self.assertEqual(plan_problem.KIND_LEVELS["grep-case"], plan_problem.WARN)
            self.assertEqual(plan_check.errors_of(got), [], "a warning never fails the check")

    def test_grep_with_i_or_on_other_file_passes(self):
        for line in (f"Test: grep -qi needle {OUT}", f"Test: grep -q -i needle {OUT}", "Test: grep -q needle other.md"):
            self.task(f"Outputs: {OUT}", line)
            self.assertEqual(plan_testcmd.check_grep_case(self.d, TID), [], line)

    def test_grep_q_on_outputs_file_is_only_checked_in_the_test_line(self):
        self.task(f"Outputs: {OUT}", "Done: `grep -q needle " + OUT + "` holds")
        self.assertEqual(plan_testcmd.check_grep_case(self.d, TID), [])

    # C4: a research task with a Test: line and a repo Outputs path is an error asking for a dev task.

    def research_problems(self, outs, extra_line=""):
        self.task("Type: research", f"Outputs: {outs}", extra_line)
        e = {"id": TID, "depends": [], "wave": 1}
        return [p for p in plan_research.check_research(self.d, e, [e], self.repo) if p.startswith(plan_research.RESEARCH_PREFIX) and "Test:" in p]

    def test_research_with_test_line_and_repo_output_is_an_error(self):
        got = self.research_problems(OUT, "Test: test -f docs/notes.md")
        self.assertEqual(len(got), 1, got)
        self.assertIn("Type: code", got[0])

    def test_research_decoys_pass(self):
        self.assertEqual(self.research_problems(OUT), [], "research without a Test: line")
        self.assertEqual(self.research_problems(".work/s/notes.md", "Test: test -f .work/s/notes.md"), [], "Outputs under the work folder")


if __name__ == "__main__":
    unittest.main()
