"""`orch.py retry --from review` after a dev ESCALATE with no dev try left is refused: the driver would keep that report and raise the same ask again."""

import argparse
import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_orch, cli_orch_cmds, steps, steps_history
from tests.support.tmpdirs import tracked_mkdtemp

STEP = "task-1"
TASK = {"id": STEP, "owner_sonnet": False, "review_sonnet": False}


def dev_run(i, verdict, model="haiku"):
    """-> the dispatch and the report of one dev run."""
    return [
        {"ev": "dispatch", "id": i, "task": STEP, "agent": "dev", "role": "dev", "model": model},
        {"ev": "report", "id": i, "task": STEP, "role": "dev", "verdict": verdict, "file": f"report-{i}.md", "reason": "x"},
    ]


class FromReviewGuardTest(unittest.TestCase):
    def setUp(self):
        self.t = tracked_mkdtemp()
        self.w = Path(self.t, ".work", "s")
        self.w.mkdir(parents=True)
        self.log = self.w / "orch.jsonl"
        self.task_file = self.w / f"{STEP}.md"
        self.task_file.write_text("Predicted paths: a.py\nTest: x\n", encoding="utf-8")

    def retry(self, events, **kw):
        """-> the refusal text of `retry --from review` on a log of EVENTS, '' when it was accepted."""
        self.log.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        a = argparse.Namespace(**{"cmd": "retry", "stage": "s", "dir": self.t, "step": STEP, "note": "", "from_step": "review", "addendum": "", **kw})
        with mock.patch.object(cli_orch_cmds, "refresh_job"), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try:
                cli_orch.cmd_reset(a)
            except SystemExit as e:
                return str(e)
        return ""

    def events(self):
        return [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines()]

    def test_escalate_with_the_dev_tries_used_is_refused_and_writes_nothing(self):
        for evs in ([*dev_run("a1", "ESCALATE"), *dev_run("a2", "ESCALATE", "sonnet")], [*dev_run("a1", "ESCALATE"), *dev_run("a2", "ESCALATE")]):
            was = self.task_file.read_text(encoding="utf-8")
            why = self.retry(evs, addendum="use b.py")
            self.assertIn("--verify", why)
            self.assertIn(f"retry --stage s --step {STEP}", why)
            self.assertEqual(self.events(), evs)
            self.assertEqual(self.task_file.read_text(encoding="utf-8"), was)

    def test_the_refused_retry_would_raise_the_same_ask(self):
        """Why it is refused: with the marker in the log the next decision is the ask the lead already answered."""
        evs = [*dev_run("a1", "ESCALATE"), *dev_run("a2", "ESCALATE", "sonnet")]
        a = argparse.Namespace(stage="s", dir=self.t, orch_events=evs)
        before = steps.next_step(a, TASK, steps_history.history(evs, STEP), "a3")
        marked = [*evs, {"ev": "retry", "task": STEP, "from": "review", "role": "reviewer"}]
        after = steps.next_step(a, TASK, steps_history.history(marked, STEP), "a3")
        assert before is not None and after is not None
        self.assertEqual((before["action"], after["message"]), ("ask_main", before["message"]))

    def test_a_retry_that_starts_a_step_is_accepted(self):
        for evs in (
            dev_run("a1", "DONE"),
            dev_run("a1", "ESCALATE"),  # the Sonnet try is left: the retry starts it
            [*dev_run("a1", "ESCALATE"), *dev_run("a2", "DONE", "sonnet")],
            [
                *dev_run("a1", "ESCALATE"),
                *dev_run("a2", "ESCALATE", "sonnet"),
                {"ev": "report", "id": "retry-1", "task": STEP, "role": "dev", "verdict": "DONE"},
            ],
        ):
            self.assertEqual(self.retry(evs), "")
            self.assertEqual(self.events()[-1]["from"], "review")

    def test_the_plain_retry_stays_accepted(self):
        self.assertEqual(self.retry([*dev_run("a1", "ESCALATE"), *dev_run("a2", "ESCALATE", "sonnet")], from_step=""), "")


if __name__ == "__main__":
    unittest.main()
