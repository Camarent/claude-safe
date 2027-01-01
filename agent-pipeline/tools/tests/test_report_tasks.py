"""`Type: report` tasks: header parse, step sequence, `Inputs:` check, validator rule."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_files, plan_report, steps_dispatch
from tests.support.project import dry_run
from tests.support.report_tasks import two_task_project
from tests.support.report_tasks import write_file as _write
from tests.support.tmpdirs import tracked_mkdtemp

T1, T2, T3 = "task-1", "task-2", "task-3"  # task ids: asserts use these, not literals


class ParseTest(unittest.TestCase):
    def test_type_default_and_value(self):
        self.assertEqual(plan_files.task_type("# t\nUI: no\n"), "code")
        self.assertEqual(plan_files.task_type("# t\nType: Report\nUI: no\n"), "report")
        self.assertEqual(plan_files.task_type("# t\nType: weird\n"), "weird")

    def test_inputs_lines_and_commas(self):
        txt = "Inputs: a/b.txt, `tool:jq`\nInputs: after:task-1:out.csv\n"
        self.assertEqual(plan_files.task_inputs(txt), ["a/b.txt", "tool:jq", f"after:{T1}:out.csv"])
        self.assertEqual(plan_files.task_inputs("# t\n"), [])


class SequenceTest(unittest.TestCase):
    def test_report_task_has_no_quality_run_and_a_haiku_reviewer(self):
        d = two_task_project()
        rc, got, _ = dry_run(d)
        self.assertEqual(rc, 0)
        seq = [(role, model, "quality" if "qualityrun.py" in rest else "test" if "testrun.py" in rest else "") for _, role, model, rest in got]
        scripts = [x[2] for x in seq if x[2]]
        self.assertEqual(scripts.count("quality"), 1, got)  # the code task only
        self.assertEqual(scripts.count("test"), 2, got)  # both run their Test lines
        self.assertEqual([x[:2] for x in seq if x[0] == "reviewer"], [("reviewer", "haiku"), ("reviewer", "haiku")], got)
        self.assertNotIn(f"--task {T2}", " ".join(x[3] for x in got if "qualityrun" in x[3]))

    def test_is_report_reads_the_task_file(self):
        d = two_task_project()
        a = mock.Mock(dir=d, stage="s")
        self.assertTrue(steps_dispatch.is_report(a, {"id": "task-2"}))
        self.assertFalse(steps_dispatch.is_report(a, {"id": "task-1"}))
        self.assertFalse(steps_dispatch.is_report(a, {"id": "task-9"}))  # no file: code

    def test_reviewer_of_a_report_task_is_haiku_without_events(self):
        # the report-task route is gone: a Type: report task's reviewer takes its model from e1.model_for (no event: Haiku, no why)
        d = two_task_project()
        a = mock.Mock(dir=d, stage="s", orch_events=[])
        with mock.patch.object(steps_dispatch, "prompt_for", return_value="p"), mock.patch.object(steps_dispatch, "job_heads", return_value="h"):
            r = steps_dispatch.disp_reviewer(a, {"id": "task-2"}, "x")
        self.assertEqual((r["model"], r.get("why")), ("haiku", None))


class InputsTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp(prefix="report-inputs-")
        self.ws = tracked_mkdtemp(prefix="report-ws-")
        _write(os.path.join(self.ws, "dict.txt"), "x")

    def check(self, line):
        _write(os.path.join(self.d, "task-1.md"), f"# t\nInputs: {line}\n")
        return plan_report.check_type_inputs(self.d, "task-1", self.ws, self.ws)

    def test_present_relative_and_absolute_pass(self):
        self.assertEqual(self.check("dict.txt"), [])
        self.assertEqual(self.check(os.path.join(self.ws, "dict.txt")), [])

    def test_missing_input_names_task_and_input(self):
        got = self.check("dict.txt, nope.txt")
        self.assertEqual(len(got), 1)
        self.assertIn(T1, got[0])
        self.assertIn("nope.txt", got[0])

    def test_tool_found_or_missing(self):
        self.assertEqual(self.check("tool:sh"), [])
        self.assertIn("tool:no-such-tool-xyz", self.check("tool:no-such-tool-xyz")[0])

    def test_after_is_not_checked_and_no_inputs_is_unchanged(self):
        self.assertEqual(self.check(f"after:{T3}:out/none.csv"), [])
        _write(os.path.join(self.d, f"{T1}.md"), "# t\nPredicted paths: a\n")
        self.assertEqual(plan_report.check_type_inputs(self.d, T1, self.ws, self.ws), [])

    def test_unknown_type_is_an_error(self):
        _write(os.path.join(self.d, "task-1.md"), "# t\nType: weird\n")
        self.assertIn("Type", plan_report.check_type_inputs(self.d, T1, self.ws, self.ws)[0])

    def test_wired_into_the_task_file_check(self):
        self.assertIn(plan_report.check_type_inputs, vars(plan_report).values())
        self.assertIn(plan_report.check_report_validator, vars(plan_report).values())


class ValidatorRuleTest(unittest.TestCase):
    def check(self, head, test):
        d = tracked_mkdtemp(prefix="report-val-")
        _write(os.path.join(d, "task-1.md"), f"# t\n{head}Test: {test}\n")
        return plan_report.check_report_validator(d, "task-1")

    def test_existence_only_fails_for_report(self):
        for t in ("test -s out.csv", "test -f out.csv", "[ -s out.csv ]", "ls out.csv", "test -s a && test -f b"):
            got = self.check("Type: report\n", t)
            self.assertEqual(len(got), 1, t)
            self.assertIn("needs a validator script", got[0])

    def test_validator_passes(self):
        self.assertEqual(self.check("Type: report\n", "python3 -I validate.py out.csv"), [])
        self.assertEqual(self.check("Type: report\n", "test -s out.csv && python3 -I validate.py"), [])

    def test_code_task_unchanged(self):
        self.assertEqual(self.check("", "test -s out.csv"), [])


if __name__ == "__main__":
    unittest.main()
