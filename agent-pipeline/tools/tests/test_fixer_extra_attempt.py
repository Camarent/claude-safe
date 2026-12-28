"""Extra fixer attempts: after a fixer run ends failed (a needs-lead run goes to the lead, no extra session), supervise runs another session whose brief names the earlier fix report and orders another approach. Up to settings.max_extra_attempts per block folder since its newest lead retry; the count is read from the fixer_run rows, so a relaunch does not reset it. Every process is a fake."""

import contextlib
import io
import os
import sys
import tempfile
import time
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
    FIX_RUN_FAILED,
    FIXER_EXTRA_LIMIT_LINE,
    FIXES_DIR,
    ORCH_LOG,
)
from pipeline.fixer_hook import FixerSettings, record_to_stage, report_path, supervise
from pipeline.util import append_jsonl

BLOCK_TEXT = "a1: dev BLOCKED\n"
OTHER_BLOCK_TEXT = "a1: dev BLOCKED again\n"


def _header(ask_id, status):
    return f"ask id: {ask_id}\nstep: s1\ncause: code\nstatus: {status}\nproof command: pytest\n\nbody\n"


class ScriptedDriver:
    """Driver stub: returns the scripted codes in order and counts the starts."""

    def __init__(self, codes):
        self.codes = list(codes)
        self.starts = 0

    def __call__(self):
        self.starts += 1
        return self.codes.pop(0)


class ScriptedFixer:
    """Fixer stub: writes one fix report per ask with the next scripted status (no report for FIX_RUN_FAILED); keeps the brief of each session."""

    def __init__(self, statuses, stage):
        self.statuses = list(statuses)
        self.stage = stage
        self.briefs = []

    def __call__(self, _folder, runnable, reports, brief=""):
        self.briefs.append(brief)
        status = self.statuses.pop(0)
        if status == FIX_RUN_FAILED:
            return None
        os.makedirs(os.path.join(self.stage, FIXES_DIR), exist_ok=True)
        for ask, report in zip(runnable, reports, strict=True):
            with open(report, "w", encoding="utf-8") as fh:
                fh.write(_header(ask, status))
        return None


class ExtraAttemptTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stage = os.path.join(tmp.name, "stage-x")
        os.makedirs(self.stage)
        self._write_block(BLOCK_TEXT)

    def _write_block(self, text):
        with open(os.path.join(self.stage, BLOCKED_FILE), "w", encoding="utf-8") as fh:
            fh.write(text)

    def _supervise(self, driver_codes, statuses, extra=1):
        driver = ScriptedDriver(driver_codes)
        fixer = ScriptedFixer(statuses, self.stage)
        settings = FixerSettings(enabled=True, max_runs=5, max_extra_attempts=extra)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = supervise(self.stage, self.stage, driver, fixer, lambda _folder: ["a1"], settings, record_to_stage)
        self.stderr = err.getvalue()
        return code, driver, fixer

    def test_needs_lead_run_gets_no_extra_session(self):
        code, driver, fixer = self._supervise([EXIT_BLOCKED], [FIX_NEEDS_LEAD, FIX_FIXED])
        self.assertEqual((code, driver.starts, len(fixer.briefs)), (EXIT_BLOCKED, 1, 1))
        self.assertEqual(self.stderr, "")

    def test_failed_run_gets_extra_session_naming_its_report(self):
        code, driver, fixer = self._supervise([EXIT_BLOCKED, EXIT_OK], [FIX_RUN_FAILED, FIX_FIXED])
        self.assertEqual((code, driver.starts), (EXIT_OK, 2))
        self.assertEqual(fixer.briefs[0], "")
        self.assertIn(report_path(self.stage, "a1"), fixer.briefs[1])
        self.assertIn("another approach", fixer.briefs[1])

    def test_failed_run_gets_extra_session(self):
        code, driver, fixer = self._supervise([EXIT_BLOCKED, EXIT_OK], [FIX_RUN_FAILED, FIX_FIXED])
        self.assertEqual((code, driver.starts), (EXIT_OK, 2))
        self.assertEqual(len(fixer.briefs), 2)

    def test_zero_setting_starts_no_extra_session(self):
        code, _, fixer = self._supervise([EXIT_BLOCKED], [FIX_RUN_FAILED], extra=0)
        self.assertEqual((code, len(fixer.briefs)), (EXIT_BLOCKED, 1))

    def test_extra_count_is_read_from_stored_rows(self):
        # an extra run stored by an earlier session already uses the one allowed extra attempt
        fixer_metrics.record_run(self.stage, ask_ids=["a1"], start=time.time(), end=time.time(), status=FIX_NEEDS_LEAD, extra=True)
        code, _, fixer = self._supervise([EXIT_BLOCKED], [FIX_RUN_FAILED])
        self.assertEqual((code, len(fixer.briefs)), (EXIT_BLOCKED, 1))

    def test_relaunch_does_not_reset_extra_count(self):
        code, _, fixer = self._supervise([EXIT_BLOCKED], [FIX_RUN_FAILED, FIX_RUN_FAILED])
        self.assertEqual((code, len(fixer.briefs)), (EXIT_BLOCKED, 2))
        # a relaunch on a changed block text: the first session runs, the used extra attempt is not given again
        self._write_block(OTHER_BLOCK_TEXT)
        code, _, fixer = self._supervise([EXIT_BLOCKED], [FIX_RUN_FAILED])
        self.assertEqual((code, len(fixer.briefs)), (EXIT_BLOCKED, 1))

    def test_lead_retry_resets_extra_count(self):
        code, _, fixer = self._supervise([EXIT_BLOCKED], [FIX_RUN_FAILED, FIX_RUN_FAILED])
        self.assertEqual((code, len(fixer.briefs)), (EXIT_BLOCKED, 2))
        # the lead retry comes after the stored runs and before the next ones: the stored extra attempt no longer counts
        append_jsonl(os.path.join(self.stage, ORCH_LOG), {"ev": EV_RETRY, "task": "a1", "t": time.time(), "note": "lead retry"})
        code, _, fixer = self._supervise([EXIT_BLOCKED], [FIX_RUN_FAILED, FIX_RUN_FAILED])
        self.assertEqual((code, len(fixer.briefs)), (EXIT_BLOCKED, 2))

    def test_limit_keeps_blocked_md_and_starts_no_further_session(self):
        code, _, fixer = self._supervise([EXIT_BLOCKED], [FIX_RUN_FAILED, FIX_RUN_FAILED, FIX_FIXED])
        self.assertEqual((code, len(fixer.briefs)), (EXIT_BLOCKED, 2))
        self.assertEqual(fixer.statuses, [FIX_FIXED])
        with open(os.path.join(self.stage, BLOCKED_FILE), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), BLOCK_TEXT)
        self.assertIn(FIXER_EXTRA_LIMIT_LINE.format(status=FIX_RUN_FAILED, used=1, limit=1), self.stderr.splitlines())


if __name__ == "__main__":
    unittest.main()
