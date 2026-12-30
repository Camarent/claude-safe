"""testrun runs the task's `Affected tests:` files through the project's `affected_test_cmd`, after the Test lines."""

import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import testrun
from pipeline.configuration import AFFECTED_RUN_MAX
from tests.support.tmpdirs import tracked_mkdtemp


def box(task_text, cmd=None, files=("test_a.py", "test_b.py")):
    d = tracked_mkdtemp()
    os.makedirs(f"{d}/.work/s")
    for name in files:
        with open(f"{d}/{name}", "w") as f:
            f.write("x = 1\n")
    with open(f"{d}/.work/s/t1.md", "w") as f:
        f.write("# t\n" + task_text)
    if cmd:
        with open(f"{d}/pipeline.json", "w") as f:
            json.dump({"affected_test_cmd": cmd}, f)
    return d


def run(d, code=0):
    calls = []

    def runner(argv, **kw):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, code if "ptest" in argv else 0, "", "")

    verdict, note = testrun.run("s", "t1", d, runner=runner, scan=lambda cwd, d, stage: [])
    return verdict, note, calls


class AffectedRun(unittest.TestCase):
    TASK = "Test: true\nAffected tests: test_a.py,test_b.py\n"

    def test_runs_the_affected_files_after_the_test_line(self):
        v, _note, calls = run(box(self.TASK, "ptest {files}"))
        self.assertEqual((v, calls), ("DONE", [["true"], ["ptest", "test_a.py", "test_b.py"]]))

    def test_a_red_affected_run_fails_the_task(self):
        v, note, _calls = run(box(self.TASK, "ptest {files}"), code=1)
        self.assertEqual(v, "FAIL")
        self.assertIn("ptest", note)

    def test_no_setting_or_no_line_runs_nothing_extra(self):
        self.assertEqual(run(box(self.TASK))[2], [["true"]])
        self.assertEqual(run(box("Test: true\nAffected tests: none\n", "ptest {files}"))[2], [["true"]])

    def test_a_bash_c_affected_test_cmd_runs_nothing_and_notes(self):
        v, note, calls = run(box(self.TASK, "bash -c 'ptest {files}'"))
        self.assertEqual((v, calls), ("DONE", [["true"]]))
        self.assertIn("not run", note)

    def test_files_over_the_cap_are_left_to_the_final_test(self):
        names = ",".join(f"test_{i}.py" for i in range(AFFECTED_RUN_MAX + 3))
        v, note, calls = run(box(f"Test: true\nAffected tests: {names}\n", "ptest {files}", [f"test_{i}.py" for i in range(AFFECTED_RUN_MAX + 3)]))
        self.assertEqual((v, len(calls[1]) - 1), ("DONE", AFFECTED_RUN_MAX))
        self.assertIn("3 Affected test file(s) over the cap", note)

    def test_prose_conftest_and_missing_entries_are_not_run(self):
        line = "Affected tests: test_a.py (the gate test),conftest.py,test_gone.py,tests that read docs: test_b.py"
        v, note, calls = run(box(f"Test: true\n{line}\n", "ptest {files}", ["test_a.py", "conftest.py"]))
        self.assertEqual((v, calls[1]), ("DONE", ["ptest", "test_a.py"]))
        self.assertIn("3 Affected entry(ies) not run", note)

    def test_a_bare_name_resolves_to_its_path_in_the_tree(self):
        d = box("Test: true\nAffected tests: test_deep.py\n", "ptest {files}", [])
        os.makedirs(f"{d}/pkg/tests")
        with open(f"{d}/pkg/tests/test_deep.py", "w") as f:
            f.write("x = 1\n")
        self.assertEqual(run(d)[2][1], ["ptest", "pkg/tests/test_deep.py"])

    def test_only_unrunnable_entries_run_nothing_extra(self):
        self.assertEqual(run(box("Test: true\nAffected tests: conftest.py\n", "ptest {files}", ["conftest.py"]))[2], [["true"]])

    def test_only_unrunnable_entries_say_so_in_the_note(self):
        v, note, calls = run(box("Test: true\nAffected tests: conftest.py\n", "ptest {files}", ["conftest.py"]))
        self.assertEqual((v, calls), ("DONE", [["true"]]))
        self.assertIn("1 Affected entry(ies) not run", note)

    def test_none_gives_no_note(self):
        v, note, calls = run(box("Test: true\nAffected tests: none\n", "ptest {files}"))
        self.assertEqual((v, calls), ("DONE", [["true"]]))
        self.assertNotIn("Affected entry", note)


if __name__ == "__main__":
    unittest.main()
