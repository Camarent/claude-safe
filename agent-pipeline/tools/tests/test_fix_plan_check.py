"""A fix-plan architect report runs the start checks (start_blocking_problems) at once: failing problems go back as the note of one more fix-plan run; still failing after it is the ask with the problem lines. A clean fix plan changes nothing."""

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_orch, fix_retry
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
        "- task-1 build the page - review: task\n"
        "- task-2 final check - review: task - depends: task-1\n\n"
        "## Graph\nGraph: depends\n",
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

    def test_cmd_report_fix_plan_without_e2e_writes_no_retry_note(self):
        """A fix-plan round is never blocked by the e2e rule: no retry note, no ask."""
        self.dispatch("a1")
        self.report("a1")
        self.assertEqual(self.retry_events(), [])
        self.assertIsNone(self.next_message())

    def test_cmd_next_never_asks_main_for_a_fix_plan_without_e2e(self):
        self.dispatch("a1")
        self.report("a1")
        self.dispatch("a2")
        self.report("a2")
        self.assertIsNone(self.next_message())
        self.assertEqual(self.retry_events(), [])


class FixPlanCheckTest(unittest.TestCase):
    def setUp(self):
        self.w = tracked_mkdtemp()
        self.log = os.path.join(self.w, "orch.jsonl")

    def stage(self, last_done):
        write_stage(self.w, last_done)

    def report(self, evs, verdict=DONE):
        """Record the fix-plan report REPORT with VERDICT, then run the report-side check on it."""
        append_event(self.log, {"ev": EV_REPORT, "task": FIX_TASK, "role": ARCHITECT, "verdict": verdict, "id": "a1"})
        fix_retry.plan_check_after_report(self.w, self.log, evs, REPORT, verdict)

    def events(self):
        return read_jsonl(self.log)

    def test_failing_fix_plan_report_adds_no_retry_note(self):
        """The e2e rule exempts every fix-plan round: a fix plan without an e2e task gets no retry note."""
        self.stage(DECOY_DONE)
        self.report([])
        self.assertEqual([e for e in self.events() if e["ev"] == EV_RETRY], [])

    def test_clean_fix_plan_changes_nothing(self):
        self.stage(E2E_DONE)
        self.report([])
        self.assertEqual([e for e in self.events() if e["ev"] == EV_RETRY], [])
        self.assertEqual(cli_orch.plan_check_ask(self.w, self.events()), "")

    def test_second_fix_plan_run_without_e2e_is_no_ask(self):
        self.stage(DECOY_DONE)
        self.report([])
        evs = self.events()
        self.assertEqual(cli_orch.plan_check_ask(self.w, evs), "")
        self.report(evs)  # the second run reports DONE, still without an e2e task
        self.assertEqual(cli_orch.plan_check_ask(self.w, self.events()), "")
        self.assertEqual([e for e in self.events() if e["ev"] == EV_RETRY], [])

    def test_other_step_report_is_not_checked(self):
        self.stage(DECOY_DONE)
        other = {"id": "a2", "task": "task-1", "role": "dev"}
        fix_retry.plan_check_after_report(self.w, self.log, [], other, DONE)
        self.assertFalse(os.path.exists(self.log))


if __name__ == "__main__":
    unittest.main()
