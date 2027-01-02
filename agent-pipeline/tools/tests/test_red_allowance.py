"""The allowance of a red brief outside the Predicted paths: what opens it, which files it covers, and the two script steps that check it and write its record."""

import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import testrun
from audit import taskgates
from pipeline import briefs_notes, gate_slots, red_allowance, red_origin, red_record
from pipeline.classify import env_failure
from pipeline.configuration.red_brief import RED_BRIEF_NAME, RED_ELSEWHERE, RED_ON_STAGE, RED_RECORD_FLAG
from tests.support.tmpdirs import tracked_mkdtemp

PROOF = ('File "t/a.x", line 12, in test_old',)


class AllowanceTest(unittest.TestCase):
    def setUp(self):
        self.d = Path(tracked_mkdtemp(prefix="red-allow-"))
        self.stage = self.d / ".work" / "s"
        self.stage.mkdir(parents=True)
        (self.stage / "task-1.md").write_text("Predicted paths: src/own.x\nAlso see docs/named.x\nTest: run-tests a\n", encoding="utf-8")
        self.parts: list[tuple[str, str, str]] = [("", "/r", "/w")]
        for patch in (
            mock.patch.object(red_allowance, "changed_paths", side_effect=lambda *_: (self.changed, [])),
            mock.patch.object(red_allowance.worktree_marks, "task_parts", side_effect=lambda *_: ({}, "job", self.parts)),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.changed: list[str] = []

    def brief(self, step, origin, age=0):
        path = self.stage / RED_BRIEF_NAME.format(task="task-1", id=step)
        path.write_text("x", encoding="utf-8")
        red_record.write(red_record.record_path(str(path)), origin)
        os.utime(path, (1_000_000 - age, 1_000_000 - age))
        return path

    def unproved(self, *changed):
        self.changed = list(changed)
        return red_allowance.unproved(str(self.d), "s", "task-1")

    def test_only_a_file_that_the_reproduced_red_names_may_change(self):
        self.brief("a3", red_record.Origin((RED_ON_STAGE + "x",), PROOF, ("src/before.x",)))
        self.assertEqual(self.unproved("src/own.x", "t/a.x", "src/before.x", "docs/named.x"), "")
        line = self.unproved("src/own.x", "t/a.x", "t/other.x")
        self.assertIn("FAIL outside the Predicted paths: t/other.x.", line)
        self.assertFalse(env_failure(line))

    def test_a_file_of_a_repo_in_a_subfolder_is_named_from_there(self):
        self.parts = [("app", "/r", "/w")]
        self.brief("a3", red_record.Origin((), PROOF))
        self.assertEqual(self.unproved("app/t/a.x"), "")
        self.assertIn("app/t/b.x", self.unproved("app/t/b.x"))

    def test_a_file_that_a_later_review_names_is_judged_by_it(self):
        self.brief("a3", red_record.Origin((), PROOF))
        for step, file in (("a2", "early.md"), ("a4", "late.md")):
            (self.stage / file).write_text(f"change t/{step}.x\n", encoding="utf-8")
        rows = [
            {"ev": "report", "id": "a2", "task": "task-1", "role": "reviewer", "file": str(self.stage / "early.md")},
            {"ev": "dispatch", "id": "a3", "task": "task-1", "role": "dev"},
            {"ev": "report", "id": "a4", "task": "task-1", "role": "reviewer", "file": str(self.stage / "late.md")},
        ]
        (self.stage / "orch.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        self.assertEqual(self.unproved("t/a4.x"), "")
        self.assertIn("t/a2.x", self.unproved("t/a2.x"))

    def test_only_the_newest_brief_decides(self):
        a = SimpleNamespace(stage="s", dir=str(self.d))
        old = self.brief("a3", red_record.Origin((), PROOF), age=50)
        self.assertIn(str(old), briefs_notes.scope_review_note(a, "task-1"))
        self.assertIn("weakened or deleted assertion is a finding", briefs_notes.scope_review_note(a, "task-1"))
        self.brief("a5", red_record.Origin((RED_ELSEWHERE + "x",)))
        self.assertNotIn("red-checks", briefs_notes.scope_review_note(a, "task-1"))
        self.assertIsNone(red_allowance.newest(str(self.stage), "task-1"))

    def test_a_brief_from_before_a_reset_holds_no_more(self):
        """The fixer or the lead may change any file for a red: the check is for the dev that got the brief."""
        self.brief("a3", red_record.Origin((), PROOF))
        rows: list[dict] = [{"ev": "dispatch", "id": "a3", "task": "task-1", "role": "dev"}, {"ev": "retry", "id": "a4", "task": "task-1", "from": "script"}]
        for manual, refused in ((False, True), (True, False)):
            rows[1]["manual"] = manual
            (self.stage / "orch.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
            self.assertEqual(bool(self.unproved("t/other.x")), refused)

    def test_a_brief_without_a_readable_record_allows_nothing(self):
        path = self.brief("a3", red_record.Origin((), PROOF))
        Path(red_record.record_path(str(path))).write_text("{", encoding="utf-8")
        self.assertIsNone(red_allowance.newest(str(self.stage), "task-1"))

    def test_the_refusal_keeps_what_the_last_brief_allowed(self):
        kept = red_record.Origin((RED_ON_STAGE + "x",), PROOF)
        self.brief("a3", kept)
        line = self.unproved("t/other.x")
        with mock.patch.object(red_origin.worktree_base, "live_job", return_value=None):
            self.assertEqual(red_origin.origin_of((str(self.d), "s", "task-1"), line, gate_slots.Slots(0)), kept)
            self.assertEqual(red_origin.origin_of((str(self.d), "s", "task-1"), f"x\n{line}", gate_slots.Slots(0)), red_record.Origin())


class ScriptStepsTest(unittest.TestCase):
    """Both script steps refuse an unproved file before they run anything, and write the record of a red they report."""

    def setUp(self):
        self.d = Path(tracked_mkdtemp(prefix="red-steps-"))
        (self.d / ".work" / "s").mkdir(parents=True)
        (self.d / ".work" / "s" / "task-1.md").write_text("Test: run-tests a\n", encoding="utf-8")
        (self.d / "pipeline.local.json").write_text(json.dumps({"gates": [{"name": "lint", "cmd": "mylint"}]}), encoding="utf-8")
        self.record = self.d / "report-a2.md.origin.json"

    def test_an_unproved_file_fails_the_task_in_both_steps(self):
        cfg = {"gates": [{"name": "lint", "cmd": "mylint"}]}
        with (
            mock.patch.object(red_allowance, "unproved", return_value="FAIL outside x"),
            mock.patch.object(testrun, "outside_writes", return_value=[]),
            mock.patch.object(testrun.maincheck, "no_commit", return_value=""),
        ):
            self.assertEqual(testrun._refusal(str(self.d), "s", "task-1", "Test: run-tests a\n"), ("FAIL", "FAIL outside x"))
            self.assertEqual(taskgates._gate_commands(cfg, str(self.d), "s", "task-1", "/job"), ([], ("FAIL", "FAIL outside x")))

    def test_both_steps_add_the_origin_to_a_red_and_write_its_record(self):
        origin = red_record.Origin((RED_ON_STAGE + "test_old",), PROOF)
        for module in (testrun, taskgates):
            out = io.StringIO()
            with (
                mock.patch.object(module, "run", return_value=("FAIL", "red")),
                mock.patch.object(red_origin, "origin_of", return_value=origin) as asked,
                contextlib.redirect_stdout(out),
            ):
                module.main(["--stage", "s", "--task", "task-1", "--dir", str(self.d), RED_RECORD_FLAG, str(self.record)])
            self.assertEqual(out.getvalue(), f"VERDICT: FAIL\nred\n{RED_ON_STAGE}test_old\n", module.__name__)
            self.assertEqual(asked.call_args.args[0], (str(self.d), "s", "task-1"))
            self.assertEqual(red_record.read(str(self.d / "report-a2.md")), origin, module.__name__)
            self.record.unlink()


if __name__ == "__main__":
    unittest.main()
