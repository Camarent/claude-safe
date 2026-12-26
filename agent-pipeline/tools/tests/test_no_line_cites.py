"""The shared no-line-cites check: find_line_cites finds `file.ext:N` and `line N` prose; check_no_line_cites runs on a Done line that asks for no line cites (synthetic text)."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import no_line_cites, plan_check_stage
from pipeline.configuration import LINE_CITE_PREFIX
from tests.support.tmpdirs import tracked_mkdtemp


class FindLineCites(unittest.TestCase):
    def test_a_yaml_go_toml_or_py_cite_with_a_line_is_found(self):
        for cite in ("config/app.yaml:42", "cmd/main.go:7", "pyproject.toml:120", "pipeline/plan.py:9"):
            with self.subTest(cite=cite):
                self.assertEqual(no_line_cites.find_line_cites(f"see {cite} for it"), [cite])

    def test_a_cite_with_a_range_is_found(self):
        self.assertEqual(no_line_cites.find_line_cites("the rule is in ci/build.yml:9-12"), ["ci/build.yml:9-12"])

    def test_prose_line_and_lines_numbers_are_found(self):
        self.assertEqual(no_line_cites.find_line_cites("the rule sits on lines 4-9"), ["lines 4-9"])
        self.assertEqual(no_line_cites.find_line_cites("the rule sits on line 12"), ["line 12"])

    def test_decoys_are_not_line_cites(self):
        self.assertEqual(no_line_cites.find_line_cites("bind port 8080:80 and version v1.2:3"), [])

    def test_text_without_a_line_number_has_no_cite(self):
        self.assertEqual(no_line_cites.find_line_cites("cite the symbol check_no_line_cites instead"), [])


class CheckNoLineCites(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()

    def write(self, tid, done):
        Path(self.d, tid + ".md").write_text(f"# {tid}: title\nWave: W1\nGoal: G\nDone: {done}\nTest: t\n", encoding="utf-8")

    def check(self, tid):
        return no_line_cites.check_no_line_cites(self.d, tid)

    def test_a_done_that_asks_for_no_line_cites_and_names_one_is_an_error(self):
        self.write("task-1", "C1: the page has no line cites, see config/app.yaml:42")
        got = self.check("task-1")
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith(f"{LINE_CITE_PREFIX} task-1"))

    def test_a_done_that_asks_for_no_line_cites_and_names_none_is_fine(self):
        self.write("symbol-only", "C1: the page has no line cites and names the symbol instead")
        self.assertEqual(self.check("symbol-only"), [])

    def test_a_done_without_the_ask_is_not_checked(self):
        self.write("no-ask", "C1: the page cites config/app.yaml:42")
        self.assertEqual(self.check("no-ask"), [])

    def test_wired_into_task_file_problems(self):
        # replays the plan-check path: _task_file_problems must run the check on a Done that asks for no line cites
        self.write("wired", "C1: the page has no line cites, see config/app.yaml:42")
        e = {"id": "wired", "depends": [], "wave": 1}
        probs = plan_check_stage._task_file_problems(self.d, e, [e], self.d, [], None, set())
        self.assertTrue(any(f"{LINE_CITE_PREFIX} wired" in p for p in probs), probs)


if __name__ == "__main__":
    unittest.main()
