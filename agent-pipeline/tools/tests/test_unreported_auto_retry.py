import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_wave, retry_note
from pipeline.configuration import EV_DISPATCH, EV_RETRY, UNREPORTED_RERUN_NOTE
from pipeline.ctx import Ctx
from pipeline.util import append_event, read_jsonl

TASK_TEXT = "# task-1: demo\nPredicted paths: agent-pipeline/tools/pipeline/cli_wave.py\n"


class UnreportedAutoRetryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="unreported-retry-")
        self.addCleanup(tmp.cleanup)
        self.c = Ctx(SimpleNamespace(stage="s", dir=tmp.name))
        os.makedirs(self.c.w, exist_ok=True)

    def dispatch(self, i):
        append_event(self.c.log, {"ev": EV_DISPATCH, "id": f"d{i}", "task": "task-1", "role": "dev"})

    def retries(self):
        return [e for e in read_jsonl(self.c.log) if e["ev"] == EV_RETRY]

    def test_first_miss_gets_one_rerun_with_the_canned_note(self):
        self.dispatch(1)
        self.assertEqual(cli_wave.recover_unreported(self.c), 1)
        (ev,) = self.retries()
        self.assertTrue(ev["stale"])
        self.assertEqual(ev["note"], UNREPORTED_RERUN_NOTE)
        self.assertEqual(retry_note.lint(ev["note"], TASK_TEXT), [])

    def test_second_miss_is_the_lead_call_not_a_third_run(self):
        self.dispatch(1)
        self.assertEqual(cli_wave.recover_unreported(self.c), 1)
        self.dispatch(2)
        self.assertEqual(cli_wave.recover_unreported(self.c), 0)
        self.assertEqual(len(self.retries()), 1)

    def test_exactly_one_rerun_is_allowed(self):
        # mutation check: a limit of two lets the second miss re-run too; this test then fails
        self.dispatch(1)
        self.assertEqual(cli_wave.recover_unreported(self.c), 1)
        self.dispatch(2)
        self.assertEqual(cli_wave.recover_unreported(self.c), 0)
        self.dispatch(3)
        self.assertEqual(cli_wave.recover_unreported(self.c), 0)
        self.assertEqual(len(self.retries()), 1)


if __name__ == "__main__":
    unittest.main()
