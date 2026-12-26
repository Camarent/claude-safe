import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from unittest import mock

from pipeline import cli_orch, cli_orch_verdicts, verdicts
from pipeline.cli_wave_ask import ask_text
from pipeline.configuration import EV_SESSION_END, METRICS_LOG, ORCH_LOG, WORK_DIR
from pipeline.util import append_event, read_jsonl, unreported
from tests.support.tmpdirs import tracked_mkdtemp


def dispatch(i, task):
    return {"ev": "dispatch", "id": i, "task": task, "role": "dev"}


class UnreportedTest(unittest.TestCase):
    def test_dispatch_without_report_is_pending(self):
        self.assertEqual(unreported([dispatch("a1", "alpha")]), ["a1"])

    def test_report_settles_dispatch(self):
        evs = [dispatch("a1", "alpha"), {"ev": "report", "id": "a1", "task": "alpha"}]
        self.assertEqual(unreported(evs), [])

    def test_backlog_dispatch_of_same_task_clears_stale_one(self):
        # a stale dispatch then a request dispatch of the same task: only the newer one may stay pending
        evs = [dispatch("a1", "alpha"), dispatch("a2", "alpha")]
        self.assertEqual(unreported(evs), ["a2"])

    def test_retry_and_skip_clear_dispatch(self):
        self.assertEqual(unreported([dispatch("a1", "alpha"), {"ev": "retry", "task": "alpha"}]), [])
        self.assertEqual(unreported([dispatch("a1", "alpha"), {"ev": "skip", "task": "alpha"}]), [])

    def test_other_task_does_not_clear(self):
        self.assertEqual(unreported([dispatch("a1", "alpha"), {"ev": "retry", "task": "beta"}]), ["a1"])


class SessionEndNoteTest(unittest.TestCase):
    def test_last_session_end_reason_of_the_dispatch_is_named(self):
        evs = [
            dispatch("a1", "alpha"),
            {"ev": EV_SESSION_END, "id": "a1", "reason": "wall cap"},
            {"ev": EV_SESSION_END, "id": "a1", "reason": "exit code -9"},
            {"ev": EV_SESSION_END, "id": "a2", "reason": "turn cap 40"},
        ]
        self.assertEqual(cli_orch._session_end_note(evs, "a1"), "; session ended: exit code -9")

    def test_no_session_end_event_says_unknown(self):
        evs = [dispatch("a1", "alpha")]
        self.assertEqual(cli_orch._session_end_note(evs, "a1"), "; session ended: unknown")

    def _next_message(self, events):
        # run cmd_next on a stage log with these events; -> the ask_main message it prints
        d = tracked_mkdtemp()
        w = os.path.join(d, WORK_DIR, "stg")
        os.makedirs(w)
        for e in events:
            append_event(os.path.join(w, ORCH_LOG), e)
        a = types.SimpleNamespace(dir=d, stage="stg")
        with mock.patch.object(cli_orch, "warm_index"), mock.patch.object(cli_orch, "jprint") as out:
            cli_orch.cmd_next(a)
        return out.call_args.args[0]["message"]

    def test_cmd_next_names_the_session_end_reason(self):
        msg = self._next_message([dispatch("a1", "alpha"), {"ev": EV_SESSION_END, "id": "a1", "reason": "turn cap 40"}])
        self.assertEqual(msg, "dispatch a1 was never reported; run `orch.py report --id a1`; session ended: turn cap 40")

    def test_cmd_next_without_session_end_says_unknown(self):
        msg = self._next_message([dispatch("a1", "alpha")])
        self.assertEqual(msg, "dispatch a1 was never reported; run `orch.py report --id a1`; session ended: unknown")

    def test_blocked_text_keeps_the_reason(self):
        # the lead's ask_main message reaches BLOCKED.md through ask_text: the reason stays in it
        msg = "dispatch a1 was never reported; run `orch.py report --id a1`; session ended: exit code -9"
        text = ask_text(types.SimpleNamespace(stage="s"), msg)
        self.assertIn("session ended: exit code -9", text)


class KilledRunRetryTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.log = os.path.join(self.d, "orch.jsonl")
        self.disp = {"id": "a1", "task": "alpha", "role": "dev"}

    def test_rc_minus_reason_is_unclear(self):
        self.assertTrue(verdicts.is_unclear("wave: claude rc=-9: killed"))
        self.assertFalse(verdicts.is_unclear("VERDICT line missing in a FAIL"))

    def test_rc_minus_report_is_retried_and_counted(self):
        reason = "wave: claude rc=-9: killed"
        self.assertTrue(cli_orch_verdicts.auto_retry(self.log, [], self.disp, reason))
        retries = [e for e in read_jsonl(self.log) if e["ev"] == "retry"]
        self.assertEqual([(e["auto"], e["task"]) for e in retries], [(True, "alpha")])
        metrics = read_jsonl(os.path.join(self.d, METRICS_LOG))
        self.assertEqual([(m["ev"], m["reason"]) for m in metrics], [("auto_retry", reason)])
        # counted: a second killed run of the same task and role is not retried again
        self.assertFalse(cli_orch_verdicts.auto_retry(self.log, read_jsonl(self.log), self.disp, reason))


if __name__ == "__main__":
    unittest.main()
