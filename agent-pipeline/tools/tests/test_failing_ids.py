"""final_check.failing_ids: test ids read out of a gate's output."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audit import final_check, gate_failures
from pipeline.configuration import ENV_QRUN_NO_RECORD, QRUN_CUT_MARK


class FailingIdsTest(unittest.TestCase):
    def test_unittest_count_line_is_no_id(self):
        self.assertEqual(final_check.failing_ids("FAILED (failures=1)\nFAIL: test_a (mod.Case)\n"), ["test_a (mod.Case)"])

    def test_unittest_count_line_does_not_block_a_subset_of_base_failures(self):
        job = "FAILED (failures=1)\nFAIL: test_a (mod.Case)\n"
        base = "FAILED (failures=2)\nFAIL: test_a (mod.Case)\nFAIL: test_b (mod.Case)\n"
        self.assertTrue(final_check.same_failures(job, base))

    def test_qrun_head_line_is_no_id(self):
        self.assertEqual(final_check.failing_ids("FAIL exit 1 (log: /x/qrun-1.log)\nboom\n"), [])

    def test_cut_output_is_read_from_its_full_log(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        log = os.path.join(d, "run.log")
        with open(log, "w", encoding="utf-8") as fh:
            fh.write("".join(f"FAILED t.py::t{i}\n" for i in range(1, 31)))
        cut = f"FAIL exit 1 (log: {log})\nFAILED t.py::t1\n... 25 more lines in {log}\n"
        self.assertEqual(len(gate_failures.failing_test_ids(gate_failures.full_text(cut) or "")), 30)
        self.assertTrue(final_check.same_failures(cut, cut))

    def test_cut_output_with_no_readable_log_is_never_cleared(self):
        cut = "FAIL exit 1 (log: /nonexistent-dir/run.log)\nFAILED t.py::t1\n... 25 more lines in /nonexistent-dir/run.log\n"
        self.assertIsNone(gate_failures.full_text(cut))
        self.assertFalse(final_check.same_failures(cut, cut))

    def test_findings_without_test_ids_are_compared_by_rule_file_and_count(self):
        base = "/main/src/a.py:3:1: F401 unused\n"
        self.assertTrue(final_check.same_failures("/job/x/src/a.py:8:1: F401 unused\n", base))
        for job in ("/job/x/src/a.py:3:1: F811 unused\n", "/job/x/lib/a.py:3:1: F401 unused\n", base + base):
            self.assertFalse(final_check.same_failures(job, base), job)

    def test_qrun_cut_output_holds_the_cut_mark(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        log = os.path.join(d, "run.log")
        cmd = "for i in $(seq 1 30); do echo FAILED t.py::t$i; done; exit 1"
        r = subprocess.run(
            [sys.executable, "-I", final_check.QRUN, "--log", log, "--max-lines", "8", "--", "sh", "-c", cmd],
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, ENV_QRUN_NO_RECORD: "1"},
        )
        self.assertIn(QRUN_CUT_MARK, r.stdout)
        self.assertEqual(
            len(gate_failures.failing_test_ids(gate_failures.full_text(r.stdout) or "")), 30
        )  # the real cut output reads all 30 ids from its full log

    def test_pytest_unittest_and_plain_lines(self):
        text = (
            "FAILED tests/a.py::test_x - boom\nFAIL: test_y (mod.Case.test_y)\nERROR: test_z (mod.Case)\nFAIL plain_name\nFAILED tests/a.py::test_x - again\n"
        )
        self.assertEqual(final_check.failing_ids(text), ["tests/a.py::test_x", "test_y (mod.Case.test_y)", "test_z (mod.Case)", "plain_name"])

    def test_no_id_gives_empty_and_the_list_is_capped(self):
        self.assertEqual(final_check.failing_ids("all good"), [])
        many = "\n".join(f"FAILED t.py::t{i}" for i in range(30))
        self.assertEqual(len(final_check.failing_ids(many)), 10)


if __name__ == "__main__":
    unittest.main()
