"""The writers stamp the event cause fields: a dispatch gets cause and extra_round, a report and an auto retry get reason_code, and the check-error retry reads that code."""

import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_orch, cli_orch_verdicts
from pipeline.configuration import (
    CAUSE_TEST_RUN,
    CODE_CHECK_ERROR,
    CODE_NO_REPORT,
    EV_DISPATCH,
    EV_REPORT,
    EV_RETRY,
    EXTRA_ROUND_WHY,
    MODEL_HAIKU,
    NO_REPORT_REASON,
    ORCH_LOG,
    TEST_RUN_WHY,
)
from pipeline.configuration.step_texts import CHECK_ERROR_REASON
from tests.support.tmpdirs import tracked_mkdtemp

STAGE = "s"
TASK = "task-1"
CHECK = "CHECK-ERROR: scripts/dev.sh test could not start, the harness check did not run"
REVIEW_CHECK_ERROR = f"VERDICT: FAIL\nwrong 0, risky 0, nit 0\n{CHECK}\n- C1 verdict parser: DONE\nESCALATE: none"


class _Stage(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.work = Path(self.d, ".work", STAGE)
        self.work.mkdir(parents=True)
        self.log = self.work / ORCH_LOG
        self.args = SimpleNamespace(dir=self.d, stage=STAGE)

    def events(self):
        return [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines() if x.strip()]


class DispatchFields(_Stage):
    def record(self, why):
        d = {"id": "a1", "task": TASK, "role": "dev", "agent": "dev", "model": MODEL_HAIKU, "prompt": "p", "why": why}
        cli_orch._record_dispatch(self.args, self.log, [], d)
        return self.events()[-1]

    def test_test_run_dispatch_stamps_cause(self):
        e = self.record(TEST_RUN_WHY)
        self.assertEqual((e["cause"], e["extra_round"], e["why"]), (CAUSE_TEST_RUN, False, TEST_RUN_WHY))

    def test_extra_round_dispatch_stamps_flag(self):
        e = self.record(EXTRA_ROUND_WHY)
        self.assertTrue(e["extra_round"])
        self.assertEqual(e["why"], EXTRA_ROUND_WHY)


class ReportReasonCode(_Stage):
    def test_check_error_report_stamps_reason_code(self):
        self.log.write_text(
            json.dumps({"ev": EV_DISPATCH, "id": "r1", "task": TASK, "role": "reviewer", "agent": "reviewer", "model": MODEL_HAIKU}) + "\n",
            encoding="utf-8",
        )
        args = SimpleNamespace(dir=self.d, stage=STAGE, id="r1", text=REVIEW_CHECK_ERROR, replace=False, override=False)
        with contextlib.redirect_stdout(io.StringIO()):
            cli_orch.cmd_report(args)
        rep = [e for e in self.events() if e["ev"] == EV_REPORT][-1]
        self.assertEqual((rep["reason"], rep["reason_code"]), (CHECK_ERROR_REASON, CODE_CHECK_ERROR))


class AutoRetryReasonCode(_Stage):
    def retry(self, evs):
        d = {"id": "r1", "task": TASK, "role": "reviewer"}
        return cli_orch_verdicts.auto_retry(self.log, evs, d, CHECK_ERROR_REASON)

    def test_check_error_retry_stamps_reason_code(self):
        self.assertTrue(self.retry([]))
        ev = self.events()[-1]
        self.assertEqual((ev["reason"], ev["reason_code"]), (CHECK_ERROR_REASON, CODE_CHECK_ERROR))

    def test_earlier_auto_retry_without_reason_blocks_check_error(self):
        self.assertFalse(self.retry([{"ev": EV_RETRY, "auto": True, "task": TASK, "role": "reviewer"}]))
        self.assertFalse(self.log.exists())

    def test_earlier_check_error_retry_with_code_blocks(self):
        earlier = {"ev": EV_RETRY, "auto": True, "task": TASK, "role": "reviewer", "reason_code": CODE_CHECK_ERROR}
        self.assertFalse(self.retry([earlier]))

    def test_earlier_other_retry_with_code_does_not_block(self):
        earlier = {"ev": EV_RETRY, "auto": True, "task": TASK, "role": "reviewer", "reason": NO_REPORT_REASON, "reason_code": CODE_NO_REPORT}
        self.assertTrue(self.retry([earlier]))


class AskDedupe(_Stage):
    """_log_ask skips an ask that is the same as the last event: same task text before ': ' (same_ask)."""

    def ask(self, message):
        evs = self.events() if self.log.exists() else []
        cli_orch._log_ask(self.log, evs, message)

    def test_repeated_ask_is_logged_once(self):
        self.ask(f"{TASK}: dev stuck: A")
        self.ask(f"{TASK}: dev stuck: A")
        self.assertEqual(len(self.events()), 1)

    def test_same_task_other_detail_is_not_logged_again(self):
        # Decision of C4: the dedupe key is the task text, so a second detail for the same task is not a new ask.
        self.ask(f"{TASK}: dev stuck: A")
        self.ask(f"{TASK}: dev stuck: B")
        self.assertEqual([e["message"] for e in self.events()], [f"{TASK}: dev stuck: A"])

    def test_other_task_is_logged(self):
        self.ask(f"{TASK}: dev stuck: A")
        self.ask("task-2: dev stuck: A")
        self.assertEqual(len(self.events()), 2)


if __name__ == "__main__":
    unittest.main()
