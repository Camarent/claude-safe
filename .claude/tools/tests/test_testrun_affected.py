"""testrun runs the task's `Affected tests:` files through the project's `affected_test_cmd`, after the Test lines."""

import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import testrun
from tests.support.tmpdirs import tracked_mkdtemp


def box(task_text, cmd=None):
    d = tracked_mkdtemp()
    os.makedirs(f"{d}/.work/s")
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

    def test_files_over_the_cap_are_left_to_the_final_test(self):
        names = ",".join(f"test_{i}.py" for i in range(testrun.AFFECTED_RUN_MAX + 3))
        v, note, calls = run(box(f"Test: true\nAffected tests: {names}\n", "ptest {files}"))
        self.assertEqual((v, len(calls[1]) - 1), ("DONE", testrun.AFFECTED_RUN_MAX))
        self.assertIn("3 Affected test file(s) over the cap", note)


if __name__ == "__main__":
    unittest.main()
