"""decision_replay: the frozen old reading against event_cause over recorded logs; read only, exit 1 only on a difference with no field."""

import builtins
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import report_marks as marks_reader
from pipeline.configuration import (
    BLOCKED,
    CAUSE_JOB_CHECK,
    CAUSE_OTHER,
    CAUSE_TEST_RUN,
    DEV,
    DONE,
    ENV_REPAIR_WHY,
    EVENT_ANSWERS_KEY,
    EVENT_CAUSE_KEY,
    EVENT_KIND_KEY,
    EVENT_KNOWN_KEY,
    EVENT_MARKS_KEY,
    EXTRA_ROUND_WHY,
    FAIL,
    JOB_CHECK_WHY,
    KIND_FIX_PLAN,
    KIND_OTHER,
    MARK_PLAN_ERROR,
    PASS,
    REVIEWER,
    TEST_RUN_WHY,
)
from retro import decision_replay as dr

TOOL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "retro", "decision_replay.py")
FIX_TASK = "task-2"  # a fix task id that the dispatch log names; fixed text, not a path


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

    def dispatch_kinds(self, _evs):
        return {}

    def step_kind(self, e, _kinds):
        return e.get(EVENT_KIND_KEY, KIND_OTHER)

    def fix_task_ids(self, _evs, _tasks, _folder):
        return set()

    def e2e_task(self, _text):
        return False

    def is_per_file_task(self, _text):
        return False

    def asks_no_line_cites(self, _text, _done):
        return False

    def says_mock(self, _text):
        return False

    def says_subprocess(self, _text):
        return False

    def reviewer_before(self, _full, _mine, _dev):
        return None

    def gate_dispatch(self, _full, _mine, _failure):
        return None

    def ran_for(self, _full, _mine, _report, _cause):
        return False

    def batch_covered(self, _evs, _i, _done):
        return False

    def report_marks(self, e):
        return marks_reader.marks(e)


class _DifferentMarksReader(_StandInReader):
    """The stand-in with a PLAN-ERROR mark that never matches the old text reading: a difference on every report with a file."""

    def report_marks(self, e):
        return {**marks_reader.marks(e), MARK_PLAN_ERROR: "a reading the old text never gives"}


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

    def _task(self, folder: str, name: str, body: str = "") -> None:
        os.makedirs(os.path.join(self.root, folder), exist_ok=True)
        with open(os.path.join(self.root, folder, name + ".md"), "w", encoding="utf-8") as fh:
            fh.write(f"# {name}\n{body}")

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

    def test_task_prefixes_agree_with_real_reader(self):
        self._log(
            "stage/orch.jsonl",
            [
                {"ev": "dispatch", "id": "d1", "task": "fix-plan-1", "role": "architect"},
                {"ev": "dispatch", "id": "d2", "task": "audit-sec", "role": "reviewer"},
                {"ev": "dispatch", "id": "d3", "task": "merge-w1", "role": "script"},
                {"ev": "dispatch", "id": "d4", "task": "task-1", "role": "dev"},
            ],
        )
        code, out = self._main()
        self.assertEqual(code, 0)
        self.assertIn("0 differences", out)

    def test_kind_difference_with_dispatch_kind_field_is_printed_and_exits_zero(self):
        self._log("stage/orch.jsonl", [{"ev": "dispatch", "id": "d1", "task": "task-1", "role": "dev", EVENT_KIND_KEY: KIND_FIX_PLAN}])
        code, out = self._main()
        self.assertEqual(code, 0)
        self.assertIn(f"kind: old {KIND_OTHER!r} new {KIND_FIX_PLAN!r}", out)

    def test_kind_difference_without_field_exits_one(self):
        self._log("stage/orch.jsonl", [{"ev": "dispatch", "id": "d1", "task": "fix-plan-1", "role": "architect"}])
        code, out = self._main(_StandInReader())
        self.assertEqual(code, 1)
        self.assertIn(f"kind: old {KIND_FIX_PLAN!r} new {KIND_OTHER!r}", out)

    def test_report_kind_takes_the_kind_of_its_dispatch_with_field(self):
        self._log(
            "stage/orch.jsonl",
            [
                {"ev": "dispatch", "id": "d1", "task": "task-1", "role": "dev", EVENT_KIND_KEY: KIND_FIX_PLAN},
                {"ev": "report", "id": "d1", "task": "task-1", "role": "dev"},
            ],
        )
        code, out = self._main()
        self.assertEqual(code, 0)
        self.assertIn(f"stage/orch.jsonl:2: kind: old {KIND_OTHER!r} new {KIND_FIX_PLAN!r}", out)

    def test_report_kind_without_dispatch_kind_exits_one(self):
        self._log("stage/orch.jsonl", [{"ev": "report", "id": "d9", "task": "fix-plan-1", "role": "architect"}])
        code, out = self._main(_StandInReader())
        self.assertEqual(code, 1)
        self.assertIn(f"stage/orch.jsonl:1: kind: old {KIND_FIX_PLAN!r} new {KIND_OTHER!r}", out)

    def test_fix_task_difference_with_known_key_is_printed_and_exits_zero(self):
        self._task("stage", "task-1")
        self._task("stage", "task-2")
        self._log(
            "stage/orch.jsonl",
            [
                {"ev": "dispatch", "id": "d1", "task": "fix-plan-1", "role": "architect", EVENT_KIND_KEY: KIND_FIX_PLAN, EVENT_KNOWN_KEY: ["task-1"]},
                {"ev": "report", "id": "d1", "task": "fix-plan-1", "role": "architect"},
                {"ev": "dispatch", "id": "d2", "task": "task-2", "role": "dev"},
            ],
        )
        code, out = self._main()
        self.assertEqual(code, 0)
        self.assertIn(f"fix_tasks: old [{FIX_TASK!r}] new []", out)

    def test_fix_task_difference_without_known_key_exits_one(self):
        self._task("stage", "task-2")
        self._log(
            "stage/orch.jsonl",
            [
                {"ev": "report", "id": "d0", "task": "fix-plan-1", "role": "architect"},
                {"ev": "dispatch", "id": "d2", "task": "task-2", "role": "dev"},
            ],
        )
        code, out = self._main(_StandInReader())
        self.assertEqual(code, 1)
        self.assertIn(f"stage/orch.jsonl:0: fix_tasks: old [{FIX_TASK!r}] new []", out)

    def test_task_file_difference_without_header_exits_one(self):
        self._task("stage", "task-1", "Done: the e2e check runs in a browser\n")
        self._log("stage/orch.jsonl", [])
        code, out = self._main(_StandInReader())
        self.assertEqual(code, 1)
        self.assertIn("task-1.md:0: e2e: old True new False", out)
        self.assertIn("1 differences", out)

    def test_covers_header_overrides_prose_and_exits_zero(self):
        self._task("stage", "task-1", "Covers: none\nDone: the e2e check runs in a browser\n")
        self._log("stage/orch.jsonl", [])
        code, out = self._main()
        self.assertEqual(code, 0)
        self.assertIn("task-1.md:0: e2e: old True new False", out)
        self.assertIn("1 differences", out)

    def test_reviewer_pairing_difference_without_answers_exits_one(self):
        self._log(
            "stage/orch.jsonl",
            [
                {"ev": "report", "id": "r1", "task": "task-1", "role": REVIEWER, "verdict": FAIL},
                {"ev": "report", "id": "d2", "task": "task-1", "role": DEV, "verdict": DONE},
            ],
        )
        code, out = self._main(_StandInReader())
        self.assertEqual(code, 1)
        self.assertIn(f"stage/orch.jsonl:0: reviewer_before: old {('d2', 'r1')!r} new {('d2', None)!r}", out)

    def test_probed_log_reviewer_pairing_gives_none_on_both_sides(self):
        self._log(
            "stage/orch.jsonl",
            [
                {"ev": "report", "id": "rv1", "task": "task-1", "role": REVIEWER, "verdict": FAIL},
                {"ev": "report", "id": "rv2", "task": "task-1", "role": REVIEWER, "verdict": PASS},
                {"ev": "report", "id": "dv1", "task": "task-1", "role": DEV, "verdict": BLOCKED},
            ],
        )
        code, out = self._main()
        self.assertEqual(code, 0)
        self.assertNotIn("reviewer_before", out)

    def test_reordered_reviewer_pairing_with_answers_is_printed_and_exits_zero(self):
        self._log(
            "stage/orch.jsonl",
            [
                {"ev": "report", "id": "r1", "task": "task-1", "role": REVIEWER, "verdict": FAIL},
                {"ev": "report", "id": "r2", "task": "task-1", "role": REVIEWER, "verdict": FAIL},
                {"ev": "dispatch", "id": "d2", "task": "task-1", "role": DEV, EVENT_ANSWERS_KEY: "r1"},
                {"ev": "report", "id": "d2", "task": "task-1", "role": DEV, "verdict": DONE},
            ],
        )
        code, out = self._main()
        self.assertEqual(code, 0)
        self.assertIn(f"stage/orch.jsonl:0: reviewer_before: old {('d2', 'r2')!r} new {('d2', 'r1')!r}", out)

    def test_batch_covered_difference_without_answers_exits_one(self):
        self._log(
            "stage/orch.jsonl",
            [
                {"ev": "report", "id": "d1", "task": "task-1", "role": DEV, "verdict": DONE},
                {"ev": "dispatch", "id": "m1", "task": "merge-w1", "role": "script", "tasks": ["task-1"]},
            ],
        )
        code, out = self._main(_StandInReader())
        self.assertEqual(code, 1)
        self.assertIn(f"stage/orch.jsonl:0: batch_covered: old {('task-1', True)!r} new {('task-1', False)!r}", out)

    def test_ran_for_difference_without_answers_exits_one(self):
        self._log(
            "stage/orch.jsonl",
            [
                {"ev": "report", "id": "d1", "task": "task-1", "role": DEV, "verdict": DONE},
                {"ev": "dispatch", "id": "j1", "task": "task-1", "role": "script", "why": JOB_CHECK_WHY},
            ],
        )
        code, out = self._main(_StandInReader())
        self.assertEqual(code, 1)
        self.assertIn(f"stage/orch.jsonl:0: ran_for: old {('d1', CAUSE_JOB_CHECK, True)!r}", out)

    def test_task_files_of_a_folder_without_log_are_not_read(self):
        self._task("stage", "task-1", "Done: the e2e check runs in a browser\n")
        code, out = self._main(_StandInReader())
        self.assertEqual(code, 0)
        self.assertIn("0 logs", out)


class CommandLine(_Case):
    def test_run_with_python_isolated_writes_nothing(self):
        self._log("stage/orch.jsonl", [{"ev": "report", "id": "d1", "reason": "no clear verdict"}])
        before = _snapshot(self.root)
        done = subprocess.run([sys.executable, "-I", TOOL, self.root], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("1 logs", done.stdout)
        self.assertEqual(_snapshot(self.root), before)


REPORT_TEXT = (
    "PLAN-ERROR: task file names the wrong path\n"
    "SPEC-CONFLICT: the brief and the task file disagree\n"
    "EXACT-FIX: agent-pipeline/tools/retro/decision_replay.py:12 rename the constant\n"
    "ESCALATE: PLAN GAP: missing: no such symbol\n"
    "BLOCKED: NO FIX: the tool is not installed\n"
    "Gates: check RAN pass\n"
    "diff-sha: 0a1b2c3d\n"
    "VERDICT: FAIL\n"
    "wrong 0, risky 0, nit 2\n"
)


class ReportMarkCases(_Case):
    def _report(self, rel: str, text: str) -> str:
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def test_real_readers_agree_with_old_text_reading(self):
        report = self._report("stage/r1.md", REPORT_TEXT)
        self._log("stage/orch.jsonl", [{"ev": "report", "id": "d1", "task": "task-1", "role": "reviewer", "verdict": FAIL, "file": report}])
        code, out = self._main()
        self.assertEqual(code, 0)
        self.assertIn("0 differences", out)

    def test_mark_difference_on_event_without_marks_exits_one(self):
        report = self._report("stage/r1.md", REPORT_TEXT)
        self._log("stage/orch.jsonl", [{"ev": "report", "id": "d1", "task": "task-1", "role": "reviewer", "verdict": FAIL, "file": report}])
        code, out = self._main(_DifferentMarksReader())
        self.assertEqual(code, 1)
        self.assertIn(f"{MARK_PLAN_ERROR}: old 'task file names the wrong path' new 'a reading the old text never gives'", out)

    def test_mark_difference_on_event_with_marks_is_printed_and_exits_zero(self):
        report = self._report("stage/r1.md", REPORT_TEXT)
        event = {"ev": "report", "id": "d1", "task": "task-1", "role": "reviewer", "verdict": FAIL, "file": report, EVENT_MARKS_KEY: {}}
        self._log("stage/orch.jsonl", [event])
        code, out = self._main(_DifferentMarksReader())
        self.assertEqual(code, 0)
        self.assertIn(f"{MARK_PLAN_ERROR}: old 'task file names the wrong path'", out)

    def test_report_file_with_undecodable_byte_does_not_crash(self):
        report = os.path.join(self.root, "stage", "bad.md")
        os.makedirs(os.path.dirname(report), exist_ok=True)
        with open(report, "wb") as fh:
            fh.write(b"VERDICT: FAIL\n\xff\n")
        self._log("stage/orch.jsonl", [{"ev": "report", "id": "d1", "task": "task-1", "role": "reviewer", "verdict": FAIL, "file": report}])
        code, out = self._main()
        self.assertEqual(code, 0)
        self.assertIn("0 differences", out)

    def test_report_file_missing_is_skipped(self):
        missing = os.path.join(self.root, "stage", "gone.md")
        self._log("stage/orch.jsonl", [{"ev": "report", "id": "d1", "task": "task-1", "role": "reviewer", "verdict": FAIL, "file": missing}])
        code, out = self._main(_DifferentMarksReader())
        self.assertEqual(code, 0)
        self.assertIn("0 differences", out)

    def test_gate_line_agrees_with_old_text_reading(self):
        report = self._report("stage/r1.md", "VERDICT: FAIL\njudge FAIL [test_run]: the check failed\n")
        self._log("stage/orch.jsonl", [{"ev": "report", "id": "d1", "task": "task-1", "role": "reviewer", "verdict": FAIL, "file": report}])
        code, out = self._main()
        self.assertEqual(code, 0)
        self.assertIn("0 differences", out)

    def test_nit_only_counts_with_cited_bullet_agree_with_old_text_reading(self):
        report = self._report("stage/r1.md", "VERDICT: PASS\nwrong 0, risky 0, nit 1\n- agent-pipeline/tools/retro/decision_replay.py:12 rename the constant\n")
        self._log("stage/orch.jsonl", [{"ev": "report", "id": "d1", "task": "task-1", "role": "reviewer", "verdict": PASS, "file": report}])
        code, out = self._main()
        self.assertEqual(code, 0)
        self.assertIn("0 differences", out)

    def test_report_file_that_cannot_be_opened_is_skipped(self):
        report = self._report("stage/r1.md", REPORT_TEXT)
        self._log("stage/orch.jsonl", [{"ev": "report", "id": "d1", "task": "task-1", "role": "reviewer", "verdict": FAIL, "file": report}])

        def guarded_open(path, *args, **kwargs):
            if path == report:
                raise PermissionError(13, "Permission denied", path)
            return builtins.open(path, *args, **kwargs)

        with mock.patch.object(dr, "open", guarded_open, create=True):
            code, out = self._main(_DifferentMarksReader())
        self.assertEqual(code, 0)
        self.assertIn("0 differences", out)


if __name__ == "__main__":
    unittest.main()
