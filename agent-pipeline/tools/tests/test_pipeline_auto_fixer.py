"""pipeline/fixer_hook.py supervise under the pause hook: stub wave runner and stub fixer; the fixer settings (the --no-fixer option, the project key) switch the hook off."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from repo_layout import pipeline_src

sys.path.insert(0, str(pipeline_src() / "tools"))

from pipeline import fixer_hook
from pipeline.configuration import BLOCKED_FILE, EXIT_BLOCKED, EXIT_OK, FIX_FIXED, FIXER_KEY, MOVED_ASK, ORCH_LOG, STAGE_OPT
from pipeline.fixer_hook import FixerSettings
from pipeline.pipeline_moved import MOVED_LINE

ON = FixerSettings(enabled=True, max_runs=2)
OFF = FixerSettings(enabled=False, max_runs=2)


def _header(ask_id, status):
    return f"ask id: {ask_id}\nstep: {ask_id}\ncause: code\nstatus: {status}\nproof command: pytest\n\nbody\n"


class Harness:
    """Scripted wave exits; a stub fixer that writes one report per ask; a recorder. Notes overlap of driver and fixer."""

    def __init__(self, stage, exits, asks, write_reports=True, status=FIX_FIXED):
        self.stage = stage
        self.exits = list(exits)
        self.asks = list(asks)
        self.write_reports = write_reports
        self.status = status
        self.calls = []
        self.records = []
        self.busy = False
        self.overlap = False

    def run_driver(self):
        self.calls.append("driver")
        self.overlap = self.overlap or self.busy
        return self.exits.pop(0)

    def run_fixer(self, stage, asks, reports):
        self.calls.append("fixer")
        self.busy = True
        if self.write_reports:
            for ask, path in zip(asks, reports, strict=True):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(_header(ask, self.status))
        self.busy = False

    def read_asks(self, stage):
        return list(self.asks)

    def record(self, stage, asks, start, end, status, usage=None):
        self.records.append((list(asks), status))

    def supervise(self, settings=ON):
        return fixer_hook.supervise(self.stage, self.run_driver, self.run_fixer, self.read_asks, settings, self.record)


class PauseLoopTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stage = os.path.join(tmp.name, "S")

    def test_pause_with_open_ask_runs_one_fixer_then_relaunches(self):
        h = Harness(self.stage, [EXIT_BLOCKED, EXIT_OK], ["a"])
        self.assertEqual(h.supervise(), EXIT_OK)
        self.assertEqual(h.calls, ["driver", "fixer", "driver"])
        self.assertEqual(h.records, [(["a"], FIX_FIXED)])

    def test_same_ask_returning_stops_at_max_runs(self):
        h = Harness(self.stage, [EXIT_BLOCKED, EXIT_BLOCKED, EXIT_BLOCKED], ["a"])
        self.assertEqual(h.supervise(), EXIT_BLOCKED)
        self.assertEqual(h.calls, ["driver", "fixer", "driver", "fixer", "driver"])

    def test_no_report_counts_failed(self):
        h = Harness(self.stage, [EXIT_BLOCKED], ["a"], write_reports=False)
        self.assertEqual(h.supervise(), EXIT_BLOCKED)
        self.assertEqual(h.records, [(["a"], "failed")])

    def test_driver_never_runs_while_fixer_runs(self):
        h = Harness(self.stage, [EXIT_BLOCKED, EXIT_OK], ["a"])
        h.supervise()
        self.assertFalse(h.overlap)

    def test_switched_off_driver_exits_blocked_no_fixer(self):
        h = Harness(self.stage, [EXIT_BLOCKED], ["a"])
        self.assertEqual(h.supervise(OFF), EXIT_BLOCKED)
        self.assertEqual(h.calls, ["driver"])

    def test_moved_stop_relaunches_with_no_fixer_and_no_record(self):
        h = Harness(self.stage, [EXIT_BLOCKED, EXIT_OK], [MOVED_ASK])
        self.assertEqual(h.supervise(), EXIT_OK)
        self.assertEqual(h.calls, ["driver", "driver"])
        self.assertEqual(h.records, [])

    def test_moved_stop_that_repeats_ends_blocked_at_max_runs(self):
        h = Harness(self.stage, [EXIT_BLOCKED, EXIT_BLOCKED, EXIT_BLOCKED], [MOVED_ASK])
        self.assertEqual(h.supervise(), EXIT_BLOCKED)
        self.assertEqual(h.calls, ["driver", "driver", "driver"])
        self.assertEqual(h.records, [])

    def test_moved_stop_with_fixer_switched_off_exits_blocked(self):
        h = Harness(self.stage, [EXIT_BLOCKED], [MOVED_ASK])
        self.assertEqual(h.supervise(OFF), EXIT_BLOCKED)
        self.assertEqual(h.calls, ["driver"])


class ReadAsksTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stage = tmp.name

    def test_steps_of_blocked_lines_each_once(self):
        with open(os.path.join(self.stage, BLOCKED_FILE), "w", encoding="utf-8") as fh:
            fh.write("merge-w1: FAIL no conflict\nmerge-w1: other cause\nreview-b: review failed\n")
        with open(os.path.join(self.stage, ORCH_LOG), "w", encoding="utf-8") as fh:
            fh.write('{"ev": "dispatch", "task": "merge-w1"}\n{"ev": "dispatch", "task": "review-b"}\n')
        self.assertEqual(fixer_hook.read_open_asks(self.stage), ["merge-w1", "review-b"])

    def test_no_blocked_file_no_asks(self):
        self.assertEqual(fixer_hook.read_open_asks(self.stage), [])

    def test_moved_line_is_the_relaunch_ask(self):
        with open(os.path.join(self.stage, BLOCKED_FILE), "w", encoding="utf-8") as fh:
            fh.write(f"{MOVED_LINE}\nchanged: pipeline/x.py\nmerge-w1: FAIL no conflict\n")
        self.assertEqual(fixer_hook.read_open_asks(self.stage), [MOVED_ASK])


class StageOfTests(unittest.TestCase):
    def test_names_of_wave_calls(self):
        self.assertEqual(fixer_hook.stage_of(["run", "NAME"]), "NAME")
        self.assertEqual(fixer_hook.stage_of(["run", STAGE_OPT, "S"]), "S")
        self.assertEqual(fixer_hook.stage_of(["feature", "--feature", "F"]), "F")
        self.assertIsNone(fixer_hook.stage_of(["run", "--other"]))


class FixerSettingsTests(unittest.TestCase):
    def test_project_key_read_from_pipeline_json(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with open(os.path.join(tmp.name, "pipeline.json"), "w", encoding="utf-8") as fh:
            fh.write('{"fixer": {"enabled": false, "max_runs": 3}}')
        settings = fixer_hook.fixer_settings(tmp.name, True)
        self.assertFalse(settings.enabled)
        self.assertEqual(settings.max_runs, 3)
        self.assertEqual(FIXER_KEY, "fixer")


if __name__ == "__main__":
    unittest.main()
