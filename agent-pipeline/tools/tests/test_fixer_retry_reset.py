"""A lead retry of an ask lets the fixer run on that ask again: fixer_run rows that ended before the retry no longer refuse it."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import fixer_metrics
from pipeline.configuration import (
    BLOCKED_FILE,
    EV_RETRY,
    EXIT_BLOCKED,
    EXIT_OK,
    FIX_FIXED,
    FIX_NEEDS_LEAD,
    FIX_PARTIAL,
    FIXES_DIR,
    ORCH_LOG,
)
from pipeline.fixer_hook import FixerSettings, block_digest, record_to_stage, supervise
from pipeline.util import append_jsonl


def _header(ask_id, status):
    return f"ask id: {ask_id}\nstep: s1\ncause: code\nstatus: {status}\nproof command: pytest\n\nbody\n"


class RetryResetTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stage = os.path.join(tmp.name, "stage-x")
        os.makedirs(self.stage)
        with open(os.path.join(self.stage, BLOCKED_FILE), "w", encoding="utf-8") as fh:
            fh.write("a1: dev BLOCKED\na2: dev BLOCKED\n")
        self.digest = block_digest(self.stage)

    def _record_run(self, ask, end, status=FIX_NEEDS_LEAD):
        fixer_metrics.record_run(self.stage, ask_ids=[ask], start=end - 1, end=end, status=status, block_digest=self.digest)

    def _retry(self, ask, t):
        append_jsonl(os.path.join(self.stage, ORCH_LOG), {"ev": EV_RETRY, "task": ask, "t": t})

    def _supervise(self, asks, max_runs=2):
        calls = []
        driver_codes = [EXIT_BLOCKED, EXIT_OK]

        def run_driver():
            calls.append("driver")
            return driver_codes.pop(0)

        def run_fixer(_folder, runnable, reports, brief=""):
            calls.append("fixer")
            os.makedirs(os.path.join(self.stage, FIXES_DIR), exist_ok=True)
            for ask, report in zip(runnable, reports, strict=True):
                with open(report, "w", encoding="utf-8") as fh:
                    fh.write(_header(ask, FIX_FIXED))
            return None

        code = supervise(self.stage, self.stage, run_driver, run_fixer, lambda folder: asks, FixerSettings(enabled=True, max_runs=max_runs), record_to_stage)
        return code, calls

    def test_retry_after_needs_lead_run_lets_ask_run_again(self):
        self._record_run("a1", end=200)
        self._retry("a1", t=300)
        code, calls = self._supervise(["a1"])
        self.assertIn("fixer", calls)
        self.assertEqual(code, EXIT_OK)

    def test_needs_lead_run_without_retry_still_refuses(self):
        self._record_run("a1", end=200)
        code, calls = self._supervise(["a1"])
        self.assertNotIn("fixer", calls)
        self.assertEqual(code, EXIT_BLOCKED)

    def test_retry_of_other_ask_still_refuses(self):
        self._record_run("a1", end=200)
        self._retry("a2", t=300)
        code, calls = self._supervise(["a1"])
        self.assertNotIn("fixer", calls)
        self.assertEqual(code, EXIT_BLOCKED)

    def test_run_ending_after_retry_still_refuses(self):
        self._retry("a1", t=100)
        self._record_run("a1", end=200)
        code, calls = self._supervise(["a1"])
        self.assertNotIn("fixer", calls)
        self.assertEqual(code, EXIT_BLOCKED)

    def test_retry_resets_max_runs_count(self):
        self._record_run("a1", end=200, status=FIX_PARTIAL)
        self._retry("a1", t=300)
        code, calls = self._supervise(["a1"], max_runs=1)
        self.assertIn("fixer", calls)
        self.assertEqual(code, EXIT_OK)

    def test_max_runs_still_counts_runs_after_retry(self):
        self._retry("a1", t=100)
        self._record_run("a1", end=200, status=FIX_PARTIAL)
        code, calls = self._supervise(["a1"], max_runs=1)
        self.assertNotIn("fixer", calls)
        self.assertEqual(code, EXIT_BLOCKED)


if __name__ == "__main__":
    unittest.main()
