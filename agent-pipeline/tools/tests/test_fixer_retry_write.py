"""The fixer hook writes the retry event a fixed report did not record: one retry per fixed ask with no retry or skip since the run started.

A hook retry never resets the max_runs counter of its ask.
"""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_orch_retry, fixer_hook, fixer_metrics, fixer_retry
from pipeline.configuration import (
    BLOCKED_FILE,
    DONE,
    ENV_AGENT_SESSION,
    EV_REPORT,
    EV_RETRY,
    EV_SKIP,
    EXIT_BLOCKED,
    EXIT_OK,
    FIX_FIXED,
    FIX_NEEDS_LEAD,
    FIX_PARTIAL,
    FIXER_RETRY_NOTE,
    FIXER_RETRY_NOTE_PREFIX,
    FIXER_RETRY_REFUSED_NOTE,
    FIXES_DIR,
    MERGE_STEP_PREFIX,
    ORCH_LOG,
    WORK_DIR,
)
from pipeline.fixer_hook import FixerSettings, block_digest, record_to_stage, supervise
from pipeline.util import append_jsonl, read_jsonl


def _header(ask_id, status):
    return f"ask id: {ask_id}\nstep: s1\ncause: code\nstatus: {status}\nproof command: pytest\n\nbody\n"


class _RetryFake:
    """A retry writer that records its calls and returns RESULT, a (written, reason) pair."""

    def __init__(self, result=(True, "")):
        self.result = result
        self.calls = []

    def __call__(self, folder, ask, note):
        self.calls.append((folder, ask, note))
        return self.result


class HookRetryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stage = os.path.join(tmp.name, "stage-x")
        os.makedirs(self.stage)
        with open(os.path.join(self.stage, BLOCKED_FILE), "w", encoding="utf-8") as fh:
            fh.write("a1: dev BLOCKED\n")
        self.digest = block_digest(self.stage)
        self.fixer_calls = 0
        self.driver_codes = []

    def _write_fixed_reports(self, asks, reports, status, event):
        os.makedirs(os.path.join(self.stage, FIXES_DIR), exist_ok=True)
        for ask, report in zip(asks, reports, strict=True):
            with open(report, "w", encoding="utf-8") as fh:
                fh.write(_header(ask, status))
        if event is not None:
            append_jsonl(os.path.join(self.stage, ORCH_LOG), {**event, "t": time.time()})

    def _supervise(self, retry_step, status=FIX_FIXED, event=None, max_runs=2, driver_codes=(EXIT_BLOCKED, EXIT_OK)):
        """Run supervise with a fixer that writes one report per ask (STATUS) and an optional orch event; -> (exit code, stderr text)."""
        codes = list(driver_codes)

        def run_driver():
            return codes.pop(0)

        def run_fixer(_folder, runnable, reports, brief=""):
            self.fixer_calls += 1
            self._write_fixed_reports(runnable, reports, status, event)
            return

        settings = FixerSettings(enabled=True, max_runs=max_runs, retry_step=retry_step)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = supervise(self.stage, self.stage, run_driver, run_fixer, lambda _folder: ["a1"], settings, record_to_stage)
        return code, err.getvalue()

    def test_fixed_report_without_retry_writes_one_retry(self):
        retry = _RetryFake()
        code, err = self._supervise(retry)
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(err, "")
        self.assertEqual(len(retry.calls), 1)
        folder, ask, note = retry.calls[0]
        self.assertEqual((folder, ask), (self.stage, "a1"))
        self.assertTrue(note.startswith(FIXER_RETRY_NOTE_PREFIX))
        self.assertIn(os.path.relpath(fixer_hook.report_path(self.stage, "a1"), self.stage), note)

    def test_retry_event_written_by_session_means_no_call(self):
        retry = _RetryFake()
        self._supervise(retry, event={"ev": EV_RETRY, "task": "a1", "note": "dev: check the import"})
        self.assertEqual(retry.calls, [])

    def test_skip_event_written_by_session_means_no_call(self):
        retry = _RetryFake()
        self._supervise(retry, event={"ev": EV_SKIP, "task": "a1", "note": "owner skip"})
        self.assertEqual(retry.calls, [])

    def test_needs_lead_and_partial_call_nothing(self):
        for status in (FIX_NEEDS_LEAD, FIX_PARTIAL):
            with self.subTest(status=status):
                retry = _RetryFake()
                self._supervise(retry, status=status, driver_codes=(EXIT_BLOCKED, EXIT_BLOCKED))
                self.assertEqual(retry.calls, [])

    def test_refused_retry_makes_run_partial_with_one_stderr_line(self):
        retry = _RetryFake(result=(False, "rebase conflict"))
        code, err = self._supervise(retry, max_runs=1, driver_codes=(EXIT_BLOCKED, EXIT_BLOCKED))
        self.assertEqual(code, EXIT_BLOCKED)
        self.assertEqual(len(retry.calls), 1)
        refusals = [line for line in err.splitlines() if "could not write the retry" in line]
        self.assertEqual(len(refusals), 1)
        self.assertIn("a1", refusals[0])
        runs = fixer_metrics.read_runs(self.stage)
        self.assertEqual([r["status"] for r in runs], [FIX_PARTIAL])

    def test_refused_orch_reason_reaches_stderr_and_fix_report(self):
        def run_orch(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 1, stdout="", stderr="orch: uncommitted edits\nretry refused: uncommitted edits in src/x.py\n")

        retry = fixer_retry.retry_step_in(self.stage, run=run_orch)
        code, err = self._supervise(retry, max_runs=1, driver_codes=(EXIT_BLOCKED, EXIT_BLOCKED))
        self.assertEqual(code, EXIT_BLOCKED)
        reason = "retry refused: uncommitted edits in src/x.py"
        refusals = [line for line in err.splitlines() if "could not write the retry" in line]
        self.assertEqual(len(refusals), 1)
        self.assertIn(reason, refusals[0])
        with open(fixer_hook.report_path(self.stage, "a1"), encoding="utf-8") as fh:
            report = fh.read()
        self.assertIn(FIXER_RETRY_REFUSED_NOTE.format(reason=reason), report.splitlines())

    def test_orch_exit_without_stderr_gives_exit_code_reason(self):
        def run_orch(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 3, stdout="", stderr="")

        retry = fixer_retry.retry_step_in(self.stage, run=run_orch)
        written, reason = retry(self.stage, "a1", "note")
        self.assertFalse(written)
        self.assertEqual(reason, "orch exit code 3")

    def test_hook_retry_does_not_reset_max_runs(self):
        # one fixed run ended at t=100; the hook's retry (note with the prefix) comes after it at t=200.
        # Only the run count of max_runs=1 may stop the ask: the hook retry must not start it over.
        fixer_metrics.record_run(self.stage, ask_ids=["a1"], start=99, end=100, status=FIX_FIXED, block_digest=self.digest)
        append_jsonl(
            os.path.join(self.stage, ORCH_LOG),
            {"ev": EV_RETRY, "task": "a1", "note": FIXER_RETRY_NOTE_PREFIX + "fix report done", "t": 200},
        )
        code, _err = self._supervise(_RetryFake(), max_runs=1, driver_codes=(EXIT_BLOCKED, EXIT_OK))
        self.assertEqual(code, EXIT_BLOCKED)
        self.assertEqual(self.fixer_calls, 0)

    def test_a_retry_of_the_fixer_itself_does_not_reset_max_runs_and_a_lead_retry_does(self):
        fixer_metrics.record_run(self.stage, ask_ids=["a1"], start=99, end=100, status=FIX_FIXED, block_digest=self.digest)
        for environ, calls in (({ENV_AGENT_SESSION: "1"}, 0), ({}, 1)):
            with self.subTest(environ=environ):
                append_jsonl(
                    os.path.join(self.stage, ORCH_LOG), {"ev": EV_RETRY, "task": "a1", "note": "done", "t": 200, **cli_orch_retry.retry_marks(environ)}
                )
                self._supervise(_RetryFake(), max_runs=1, driver_codes=(EXIT_BLOCKED, EXIT_OK))
                self.assertEqual(self.fixer_calls, calls)


class MissingRetriesTest(unittest.TestCase):
    """_missing_retries: a DONE report of a wave merge step since the run counts as answered for merge and fix-gate asks of that wave; any other ask still gets a retry."""

    SINCE = 100.0

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name

    def _report(self, task, verdict, t):
        append_jsonl(os.path.join(self.folder, ORCH_LOG), {"ev": EV_REPORT, "task": task, "verdict": verdict, "t": t})

    def test_done_merge_report_since_run_means_no_retry(self):
        merge_ask = f"{MERGE_STEP_PREFIX}1"
        self._report(merge_ask, DONE, self.SINCE + 1)
        self.assertEqual(fixer_hook._missing_retries(self.folder, [merge_ask], self.SINCE), [])

    def test_done_merge_report_before_run_still_gets_retry(self):
        merge_ask = f"{MERGE_STEP_PREFIX}1"
        self._report(merge_ask, DONE, self.SINCE - 1)
        self.assertEqual(fixer_hook._missing_retries(self.folder, [merge_ask], self.SINCE), [merge_ask])

    def test_failed_merge_report_since_run_still_gets_retry(self):
        merge_ask = f"{MERGE_STEP_PREFIX}1"
        self._report(merge_ask, "FAIL", self.SINCE + 1)
        self.assertEqual(fixer_hook._missing_retries(self.folder, [merge_ask], self.SINCE), [merge_ask])

    def test_done_report_of_non_merge_step_still_gets_retry(self):
        self._report("a1", DONE, self.SINCE + 1)
        self.assertEqual(fixer_hook._missing_retries(self.folder, ["a1"], self.SINCE), ["a1"])

    def test_done_merge_report_of_same_wave_means_no_retry_for_fix_gate_ask(self):
        self._report(f"{MERGE_STEP_PREFIX}1", DONE, self.SINCE + 1)
        self.assertEqual(fixer_hook._missing_retries(self.folder, ["fix-gate-w1", "fix-gate-w1-2"], self.SINCE), [])

    def test_done_merge_report_of_other_wave_still_gets_fix_gate_retry(self):
        self._report(f"{MERGE_STEP_PREFIX}2", DONE, self.SINCE + 1)
        self.assertEqual(fixer_hook._missing_retries(self.folder, ["fix-gate-w1"], self.SINCE), ["fix-gate-w1"])

    def test_wave_merge_done_alone_does_not_cover_late_fix_gate_ask(self):
        self._report(f"{MERGE_STEP_PREFIX}1", DONE, self.SINCE + 1)
        self.assertEqual(fixer_hook._missing_retries(self.folder, ["fix-gate-w1-late1"], self.SINCE), ["fix-gate-w1-late1"])

    def test_late_merge_done_covers_late_fix_gate_ask(self):
        self._report(f"{MERGE_STEP_PREFIX}1-late1", DONE, self.SINCE + 1)
        self.assertEqual(fixer_hook._missing_retries(self.folder, ["fix-gate-w1-late1"], self.SINCE), [])


class RealOrchRetryTest(unittest.TestCase):
    def test_real_orch_writes_retry_event_with_note(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        stage = os.path.join(tmp.name, WORK_DIR, "s")
        os.makedirs(os.path.join(stage, FIXES_DIR))
        report = os.path.join(WORK_DIR, "s", FIXES_DIR, "fix-a1.md")
        note = FIXER_RETRY_NOTE.format(report=report)
        retry = fixer_retry.retry_step_in(tmp.name)
        self.assertEqual(retry(stage, "a1", note), (True, ""))
        retries = [ev for ev in read_jsonl(os.path.join(stage, ORCH_LOG)) if ev.get("ev") == EV_RETRY]
        self.assertEqual([(ev["task"], ev["note"]) for ev in retries], [("a1", note)])
