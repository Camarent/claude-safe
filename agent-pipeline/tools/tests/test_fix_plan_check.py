"""A fix-plan architect report runs the start checks (start_blocking_problems) at once: failing problems go back as the note of one more fix-plan run; still failing after it is the ask with the problem lines. A clean fix plan changes nothing."""

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_orch
from pipeline.configuration import ARCHITECT, DONE, EV_DISPATCH, EV_REPORT, EV_RETRY, MODEL_HAIKU, ORCH_LOG, WORK_DIR
from pipeline.util import append_event, read_jsonl
from tests.support.tmpdirs import tracked_mkdtemp

E2E_DONE = "Done: an end-to-end flow runs in a browser against the running server and passes"
DECOY_DONE = "Done: the mock and unit tests pass"
FIX_TASK = "fix-plan-1"
REPORT = {"id": "a1", "task": FIX_TASK, "role": ARCHITECT}
STAGE = "stg"


def write_stage(w, last_done):
    """A ui stage (flags: ui) in folder W whose last wave has the Done line LAST_DONE; the first task is a UI task with an e2e-free Done."""
    Path(w, "TASKS.md").write_text(
        "# Stage\n\nflags: ui\n\n## Tasks\n"
        "- task-1 build the page - review: wave W1\n"
        "- task-2 final check - review: wave W2\n\n"
        "## Graph\nwave 1: task-1 | wave 2: task-2\n",
        encoding="utf-8",
    )
    Path(w, "task-1.md").write_text(f"Goal: build\nUI: yes\nPredicted paths: web/app.tsx\n{DECOY_DONE}\n", encoding="utf-8")
    Path(w, "task-2.md").write_text(f"Goal: check\n{last_done}\n", encoding="utf-8")


class FixPlanCommandTest(unittest.TestCase):
    """Drives cmd_report and cmd_next on a real stage folder: the report hook and the next-step ask, end to end."""

    def setUp(self):
        self.d = tracked_mkdtemp()
        self.w = os.path.join(self.d, WORK_DIR, STAGE)
        os.makedirs(self.w)
        write_stage(self.w, DECOY_DONE)
        self.log = os.path.join(self.w, ORCH_LOG)

    def dispatch(self, i):
        append_event(self.log, {"ev": EV_DISPATCH, "id": i, "task": FIX_TASK, "role": ARCHITECT, "agent": ARCHITECT, "model": MODEL_HAIKU})

    def report(self, i):
        """Run cmd_report for dispatch I with a DONE fix-plan report; -> nothing, the events land in the log."""
        args = SimpleNamespace(dir=self.d, stage=STAGE, id=i, text="VERDICT: DONE\nfix plan written\n", replace=False, override=False)
        with mock.patch.object(cli_orch, "jprint"):
            cli_orch.cmd_report(args)

    def next_message(self):
        """-> the ask_main message cmd_next prints, or None when it prints no ask."""
        args = SimpleNamespace(dir=self.d, stage=STAGE)
        with mock.patch.object(cli_orch, "warm_index"), mock.patch.object(cli_orch, "jprint") as out:
            cli_orch.cmd_next(args)
        printed = out.call_args.args[0] if out.call_args else {}
        return printed.get("message") if printed.get("action") == "ask_main" else None

    def retry_events(self):
        return [e for e in read_jsonl(self.log) if e["ev"] == EV_RETRY]

    def test_cmd_report_failing_fix_plan_writes_one_retry_note(self):
        self.dispatch("a1")
        self.report("a1")
        retry = self.retry_events()
        self.assertEqual(len(retry), 1)
        self.assertIn("e2e:", retry[0]["note"])
        self.assertIsNone(self.next_message())  # the retry is the last event: one more fix-plan run first

    def test_cmd_next_asks_main_when_second_fix_plan_run_still_fails(self):
        self.dispatch("a1")
        self.report("a1")
        self.dispatch("a2")
        self.report("a2")
        msg = self.next_message() or ""
        self.assertIn("still fails the plan check", msg)
        self.assertIn("e2e:", msg)
        self.assertEqual(len(self.retry_events()), 1)


class FixPlanCheckTest(unittest.TestCase):
    def setUp(self):
        self.w = tracked_mkdtemp()
        self.log = os.path.join(self.w, "orch.jsonl")

    def stage(self, last_done):
        write_stage(self.w, last_done)

    def report(self, evs, verdict=DONE):
        """Record the fix-plan report REPORT with VERDICT, then run the report-side check on it."""
        append_event(self.log, {"ev": EV_REPORT, "task": FIX_TASK, "role": ARCHITECT, "verdict": verdict, "id": "a1"})
        cli_orch.plan_check_after_report(self.w, self.log, evs, REPORT, verdict)

    def events(self):
        return read_jsonl(self.log)

    def test_failing_fix_plan_report_adds_one_retry_note_with_the_problem_lines(self):
        self.stage(DECOY_DONE)
        self.report([])
        retry = [e for e in self.events() if e["ev"] == EV_RETRY]
        self.assertEqual(len(retry), 1)
        self.assertEqual(retry[0]["task"], FIX_TASK)
        self.assertIn("e2e:", retry[0]["note"])

    def test_clean_fix_plan_changes_nothing(self):
        self.stage(E2E_DONE)
        self.report([])
        self.assertEqual([e for e in self.events() if e["ev"] == EV_RETRY], [])
        self.assertEqual(cli_orch.plan_check_ask(self.w, self.events()), "")

    def test_second_failing_run_is_the_ask_with_the_problem_lines(self):
        self.stage(DECOY_DONE)
        self.report([])
        evs = self.events()
        self.assertEqual(cli_orch.plan_check_ask(self.w, evs), "")  # the retry is the last event: one more run first
        self.report(evs)  # the second run reports DONE, still failing
        msg = cli_orch.plan_check_ask(self.w, self.events())
        self.assertIn("e2e:", msg)
        self.assertEqual(len([e for e in self.events() if e["ev"] == EV_RETRY]), 1)

    def test_other_step_report_is_not_checked(self):
        self.stage(DECOY_DONE)
        other = {"id": "a2", "task": "task-1", "role": "dev"}
        cli_orch.plan_check_after_report(self.w, self.log, [], other, DONE)
        self.assertFalse(os.path.exists(self.log))


if __name__ == "__main__":
    unittest.main()
