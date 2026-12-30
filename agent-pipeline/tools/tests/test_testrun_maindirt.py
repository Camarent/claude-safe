"""Main-checkout dirt stops a task as BLOCKED (the lead clears it); a dev's own link write stays FAIL."""

import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import testrun
from audit import taskgates
from pipeline import briefs, briefs_notes, worktree_base
from pipeline.configuration import BLOCKED, FAIL
from pipeline.configuration.limits import MAIN_DIRT_REWORK_NOTE, MAIN_WRITE_NOTE
from tests.support.tmpdirs import tracked_mkdtemp

MAIN_NOTE = MAIN_WRITE_NOTE.format(files="f (mtime t, job start t)", more=0)
LINK_NOTE = "FAIL: path outside this task's worktree: x"


def box():
    d = tracked_mkdtemp()
    os.makedirs(f"{d}/.work/s")
    with open(f"{d}/.work/s/task-1.md", "w") as f:
        f.write("# t\nTest: true\n")
    with open(f"{d}/pipeline.json", "w") as f:
        json.dump({"worktrees": True}, f)
    return d


class OutsideVerdictTest(unittest.TestCase):
    def test_main_dirt_is_blocked(self):
        self.assertEqual(testrun.outside_verdict(MAIN_NOTE), (BLOCKED, MAIN_NOTE))

    def test_link_write_is_fail(self):
        self.assertEqual(testrun.outside_verdict(LINK_NOTE), (FAIL, LINK_NOTE))

    def test_main_dirt_with_link_write_is_blocked(self):
        note = "\n".join([MAIN_NOTE, LINK_NOTE])
        self.assertEqual(testrun.outside_verdict(note)[0], BLOCKED)


class RunMainDirtTest(unittest.TestCase):
    def setUp(self):
        self.d = box()
        p = mock.patch.object(worktree_base, "live_job", return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def run_with(self, main, link):
        with (
            mock.patch.object(testrun.maincheck, "check", return_value=main),
            mock.patch.object(testrun.linkguard, "check", return_value=link),
        ):
            return testrun.run("s", "task-1", self.d, runner=mock.Mock())

    def test_main_dirt_blocks(self):
        v, note = self.run_with(MAIN_NOTE, "")
        self.assertEqual(v, BLOCKED)
        self.assertIn("git -C <main checkout> status", note)

    def test_linkwrite_still_fails(self):
        v, note = self.run_with("", LINK_NOTE)
        self.assertEqual((v, note), (FAIL, LINK_NOTE))


class TaskgatesMainDirtTest(unittest.TestCase):
    def setUp(self):
        self.d = box()
        p = mock.patch.object(worktree_base, "live_job", return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def test_taskgates_main_dirt_blocks(self):
        runner = mock.Mock()
        with (
            mock.patch.object(taskgates.testrun, "workdir", return_value=self.d),
            mock.patch.object(taskgates.final_check, "commands", return_value=["mylint"]),
            mock.patch.object(taskgates.testrun.maincheck, "check", return_value=MAIN_NOTE),
            mock.patch.object(taskgates.testrun.linkguard, "check", return_value=""),
        ):
            v, text = taskgates.run("s", "task-1", self.d, runner=runner)
        self.assertEqual(v, BLOCKED)
        self.assertIn("MAIN-DIRT:", text)
        runner.assert_not_called()


class ReworkNoteMainDirtTest(unittest.TestCase):
    def rework_file(self, text):
        d = tracked_mkdtemp()
        path = os.path.join(d, "report.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def test_main_dirt_report_adds_worktree_rule(self):
        path = self.rework_file(MAIN_NOTE + "\n")
        self.assertTrue(briefs_notes.main_dirt_report(path))
        note = briefs.rework_note(path, briefs_notes.main_dirt_report(path))
        self.assertIn(MAIN_DIRT_REWORK_NOTE, note)
        self.assertTrue(note.endswith(MAIN_DIRT_REWORK_NOTE))

    def test_no_main_dirt_is_byte_identical(self):
        path = self.rework_file("FAIL: a test broke\n")
        self.assertFalse(briefs_notes.main_dirt_report(path))
        plain = briefs.rework_note(path)
        self.assertEqual(plain, briefs.rework_note(path, False))
        self.assertNotIn(MAIN_DIRT_REWORK_NOTE, plain)
        self.assertEqual(
            plain,
            f" Rework: fix the findings in {path} first. Fix ALL of them in one pass. Your verdict words are DONE | ESCALATE | BLOCKED (the dev role in ROLES)."
            " PASS and FAIL in the quoted review belong to the reviewer, not to you. They are verbatim below:\nFAIL: a test broke\n\n",
        )

    def test_missing_file_no_flag_unchanged(self):
        self.assertEqual(briefs_notes.main_dirt_report(""), False)
        self.assertEqual(briefs.rework_note(""), "")


if __name__ == "__main__":
    unittest.main()
