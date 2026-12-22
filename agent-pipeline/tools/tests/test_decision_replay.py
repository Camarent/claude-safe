"""decision_replay: the frozen old reading against event_cause over recorded logs; read only, exit 1 only on a difference with no field."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import (
    CAUSE_OTHER,
    CAUSE_TEST_RUN,
    ENV_REPAIR_WHY,
    EVENT_CAUSE_KEY,
    EXTRA_ROUND_WHY,
    TEST_RUN_WHY,
)
from retro import decision_replay as dr

TOOL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "retro", "decision_replay.py")


class _StandInReader:
    """A reader that calls every field-less dispatch `other`: the difference the replay must catch on an event with no field."""

    def cause(self, e):
        return e.get(EVENT_CAUSE_KEY, CAUSE_OTHER)

    def extra_round(self, _e):
        return False

    def route_logged(self, _e):
        return False

    def reason_code(self, _e):
        return "other"

    def ask_task(self, _e):
        return ""


def _snapshot(root: str) -> dict:
    """Relative path -> bytes of every file under root: the replay must leave it exactly so."""
    out = {}
    for folder, _, names in os.walk(root):
        for name in names:
            full = os.path.join(folder, name)
            with open(full, "rb") as fh:
                out[os.path.relpath(full, root)] = fh.read()
    return out


class _Case(unittest.TestCase):
    """Temp stage folders, removed at teardown; every run checks the folder is unchanged."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name

    def _log(self, rel: str, events: list, raw: str = "") -> None:
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            for e in events:
                fh.write(json.dumps(e) + "\n")
            fh.write(raw)

    def _main(self, reader=None) -> tuple[int, str]:
        before = _snapshot(self.root)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dr.main([self.root]) if reader is None else dr.main([self.root], reader)
        self.assertEqual(_snapshot(self.root), before, "the replay wrote or removed a file")
        return code, out.getvalue()


class OldAgreesWithNew(_Case):
    def test_old_reading_matches_new_for_each_why(self):
        whys = [
            ("test run", "test run"),
            ("task gates", "task gates"),
            (f"{ENV_REPAIR_WHY} {TEST_RUN_WHY}", "env repair test"),
            ("E1(a): dev gate stayed red after the Haiku tries; Sonnet dev", "e1 a"),
            ("E1(c): reviewer escalated; Sonnet reviewer", "e1 c"),
            ("route: unlogged: Sonnet dispatch with no E1(x) letter", "route"),
            (f"dev reworks {EXTRA_ROUND_WHY}", "extra round"),
            ("something else", "other"),
        ]
        for why, label in whys:
            with self.subTest(label=label):
                e = {"ev": "dispatch", "id": "d1", "task": "task-1", "role": "script", "why": why}
                self.assertEqual(dr.old_cause(why), dr.event_cause.cause(e))
                self.assertEqual(dr.old_extra_round(why), dr.event_cause.extra_round(e))
                self.assertEqual(dr.old_logged(why), dr.event_cause.route_logged(e))

    def test_old_unclear_matches_new_for_each_reason(self):
        reasons = ["no clear verdict", "no report file written", "reviewer FAIL without findings", "rc=-9 killed", "all good"]
        for reason in reasons:
            with self.subTest(reason=reason):
                e = {"ev": "report", "id": "d1", "reason": reason}
                self.assertEqual(dr.old_unclear(reason), dr.event_cause.reason_code(e) != dr.CODE_OTHER)


class ReplayCases(_Case):
    def test_no_logs_prints_zero_logs_and_exits_zero(self):
        code, out = self._main()
        self.assertEqual(code, 0)
        self.assertIn("0 logs", out)

    def test_agreeing_events_give_no_difference(self):
        self._log(
            "stage/orch.jsonl",
            [
                {"ev": "dispatch", "id": "d1", "task": "task-1", "role": "script", "why": TEST_RUN_WHY},
                {"ev": "report", "id": "d1", "reason": "no clear verdict"},
                {"ev": "ask", "message": "task-1: need a decision"},
            ],
        )
        code, out = self._main()
        self.assertEqual(code, 0)
        self.assertIn("1 logs, 3 events, 0 differences, 0 unreadable lines", out)

    def test_difference_on_event_with_field_is_printed_and_exits_zero(self):
        self._log("stage/orch.jsonl", [{"ev": "dispatch", "id": "d1", "task": "task-1", "role": "script", "why": TEST_RUN_WHY, EVENT_CAUSE_KEY: CAUSE_OTHER}])
        code, out = self._main()
        self.assertEqual(code, 0)
        self.assertIn(f"cause: old {CAUSE_TEST_RUN!r} new {CAUSE_OTHER!r}", out)
        self.assertIn("1 differences", out)

    def test_difference_on_event_without_field_exits_one(self):
        self._log("stage/orch.jsonl", [{"ev": "dispatch", "id": "d1", "task": "task-1", "role": "script", "why": TEST_RUN_WHY}])
        code, out = self._main(_StandInReader())
        self.assertEqual(code, 1)
        self.assertIn("1 differences", out)

    def test_unreadable_line_is_skipped_and_counted(self):
        self._log("stage/orch.jsonl", [{"ev": "report", "id": "d1", "reason": "no clear verdict"}], raw="{not json\n[1, 2]\n")
        code, out = self._main()
        self.assertEqual(code, 0)
        self.assertIn("1 events, 0 differences, 2 unreadable lines", out)

    def test_every_log_under_folder_is_read(self):
        self._log("feature/stage-a/orch.jsonl", [{"ev": "ask", "message": "task-1: x"}])
        self._log("feature/stage-b/deep/orch.jsonl", [{"ev": "ask", "message": "task-2: y"}])
        self._log("feature/stage-b/other.jsonl", [{"ev": "ask", "message": "task-9: z"}])
        code, out = self._main()
        self.assertEqual(code, 0)
        self.assertIn("2 logs, 2 events", out)


class CommandLine(_Case):
    def test_run_with_python_isolated_writes_nothing(self):
        self._log("stage/orch.jsonl", [{"ev": "report", "id": "d1", "reason": "no clear verdict"}])
        before = _snapshot(self.root)
        done = subprocess.run([sys.executable, "-I", TOOL, self.root], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("1 logs", done.stdout)
        self.assertEqual(_snapshot(self.root), before)


if __name__ == "__main__":
    unittest.main()
