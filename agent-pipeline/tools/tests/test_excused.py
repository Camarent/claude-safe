"""Behaviour a dev or a reviewer saw and left (excused): the three real cases that were seen, called intended and lost in a report text."""

import argparse
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cs_report
from pipeline import excused
from pipeline.briefs import prompt_for
from pipeline.configuration import ENV_AGENT_KIND, ENV_REPORT_FILE, ENV_REPORT_STEP, project, report_input_path
from pipeline.report_marks import status_fence
from tests.support.criteria_texts import ENTRY, FIRST, REWRITTEN, task
from tests.support.exam_brief import first_brief
from tests.support.tmpdirs import tracked_mkdtemp

CAP = {"does": "a session with no transcript and a cap set gets cap_hit true", "because": "the rule C2 asks for, so not a defect", "against": "none"}
MARKS = {
    "does": "_read_marks unions all running files, so a path listed in any one of them counts as kept",
    "because": "the Done text says EVERY, the code matches the reading that a listed path is kept",
    "against": "none",
}
MARKS_DONE = (
    "C1: while a running-session file exists in the git folder of a checkout, gitx.py treats a nested .git below that checkout as planted when its path is not "
    "in the list of EVERY running file there, is not under a listed folder, and its git folder is not inside the checkout's real common git folder"
)
TREE = {
    "does": "a task tree that fails the same way but prints other test counts records task_red false",
    "because": "conservative by design",
    "against": "none",
}


class ClashTest(unittest.TestCase):
    def clash(self, row, done, sentences=()):
        return excused.clash(row["does"], task(done), sentences)

    def test_the_opposite_outcome_of_a_criterion_is_a_clash(self):
        self.assertIn("no transcript and no cap_hit gives false", self.clash(CAP, FIRST))

    def test_the_same_case_under_the_rewritten_criterion_is_left_to_the_examiner(self):
        self.assertEqual(self.clash(CAP, REWRITTEN, ["cap_hit uses the answer count, as the warning does, with a test"]), "")

    def test_an_exception_to_a_clause_that_says_every_is_a_clash(self):
        self.assertTrue(self.clash(MARKS, MARKS_DONE).startswith("C1: "))

    def test_a_red_tree_that_counts_as_green_goes_against_its_criterion(self):
        self.assertTrue(self.clash(TREE, "C1: the record gets task_red true when a task tree is red, false when all checked trees are green"))

    def test_the_done_sentence_of_the_entry_counts_too(self):
        row = {"does": "some answers of a session in a sub folder are left out of the count", "because": "rare", "against": "none"}
        self.assertIn("the entry", self.clash(row, "C1: x", ["the count holds every answer of the session"]))
        self.assertEqual(self.clash(row, "C1: x", ["the log names every session"]), "")  # one shared word says too little

    def test_plain_notes_are_no_clash(self):
        for does in ("the log line is longer than before", "an empty file gives an empty list", "the lock file stays after a crash"):
            with self.subTest(does):
                self.assertEqual(self.clash({**CAP, "does": does}, FIRST, ["cap_hit uses the answer count"]), "")


class ReportTest(unittest.TestCase):
    """`cs-report write` in a stage whose task carries an entry."""

    def setUp(self):
        self.d = Path(tracked_mkdtemp()).resolve()
        self.stage = self.d / ".work" / "s"
        for name in ("reports", "feedback"):
            (self.stage / name).mkdir(parents=True)
        (self.stage / "feedback" / "entries.md").write_text(ENTRY + "\n", encoding="utf-8")
        self.report = self.stage / "reports" / "report-a1.md"

    def write(self, role, word, done, step="task-4", **fields):
        (self.stage / "task-4.md").write_text(task(done), encoding="utf-8")
        claims = {"claims": {f"C{n}": "no test: a stub" for n in range(1, 4)}} if role == "dev" else {}
        text = json.dumps({"verdict": word, **claims, **fields}) + "\nmutation: x\na.py:3 x"
        Path(report_input_path(str(self.report))).write_text(text, encoding="utf-8")
        err = io.StringIO()
        env = {ENV_AGENT_KIND: role, ENV_REPORT_FILE: str(self.report), ENV_REPORT_STEP: step}
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = cs_report.main(["write"], env, self.d)
        return code, err.getvalue()

    def test_a_missing_field_is_refused_in_the_session_with_the_line_to_add(self):
        for role, word in (("dev", "DONE"), ("reviewer", "PASS")):
            with self.subTest(role):
                code, err = self.write(role, word, FIRST)
                self.assertEqual(code, 1)
                self.assertIn('the field "excused" is missing: add `"excused": []`', err)
                self.assertFalse(self.report.exists())  # nothing for the driver to fail
                self.assertEqual(self.write(role, word, FIRST, excused=[]), (0, ""))  # the same session, its next call
                self.assertIn(f"VERDICT: {word}", self.report.read_text(encoding="utf-8"))
                self.report.unlink()

    def test_a_row_that_says_what_it_goes_against_blocks_the_pass_and_the_done(self):
        for role, word, way in (("dev", "DONE", "PLAN GAP"), ("reviewer", "PASS", "wrong finding")):
            for against, named in (("C3", "C3: the answer count stands in one function"), ("entry", "the entry")):
                with self.subTest(role=role, against=against):
                    code, err = self.write(role, word, FIRST, excused=[{**CAP, "against": against}])
                    self.assertEqual(code, 1)
                    self.assertIn(f"goes against {named}", err)
                    self.assertIn(way, err)
                    self.assertIn(f"if it does not go against {'the entry' if against == 'entry' else against}, write `none`", err)

    def test_a_fail_and_a_task_without_an_entry_owe_nothing(self):
        finding = {"id": "F1", "severity": "wrong", "file": "a.py", "line": 3, "text": "x"}
        self.assertEqual(self.write("reviewer", "FAIL", FIRST, findings=[finding]), (0, ""))
        (self.stage / "feedback" / "entries.md").unlink()
        self.assertEqual(self.write("reviewer", "PASS", FIRST), (0, ""))

    def test_a_row_of_another_shape_is_refused(self):
        for row in ({"does": "x"}, {**CAP, "against": "the plan"}, {**CAP, "because": ""}):
            with self.subTest(row):
                self.assertIn("wrong type or shape: excused", self.write("reviewer", "PASS", FIRST, excused=[row])[1])

    def test_the_briefs_ask_for_the_field(self):
        (self.stage / "task-4.md").write_text(task(FIRST), encoding="utf-8")
        a = argparse.Namespace(dir=str(self.d), stage="s")
        for role in ("dev", "reviewer"):
            with self.subTest(role):
                self.assertIn('The field "excused"', prompt_for(a, {"id": "task-4", "title": "x"}, role, None, "a1"))

    def brief(self):
        events = [{"ev": "report", "id": "a1", "task": "task-4", "role": "reviewer", "verdict": "PASS", "file": str(self.report)}]
        (self.stage / "orch.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        return first_brief(argparse.Namespace(dir=str(self.d), stage="s"), project(str(self.d)), "audit-exam-L430")

    def test_every_other_row_reaches_the_examiner(self):
        self.assertEqual(self.write("reviewer", "PASS", REWRITTEN, excused=[CAP]), (0, ""))
        self.assertIn(f"- {CAP['does']} (left because: {CAP['because']})\n", self.brief())
        self.assertEqual(excused.facts(str(self.stage), "L9"), "")

    def test_a_clash_by_words_refuses_nothing_and_stands_in_the_brief(self):
        self.assertEqual(self.write("reviewer", "PASS", FIRST, excused=[CAP]), (0, ""))
        self.assertIn(f"(left because: {CAP['because']}) - by its words it may go against C2: no transcript and no cap_hit gives false", self.brief())

    def test_a_report_on_a_task_whose_file_is_gone_still_counts(self):
        self.write("reviewer", "PASS", FIRST, excused=[CAP])
        (self.stage / "task-4.md").unlink()
        self.assertIn(CAP["does"], self.brief())

    def test_the_brief_holds_ten_rows_clashes_first_and_names_the_report_of_the_rest(self):
        rows = [{**CAP, "does": f"the log line {n} is long"} for n in range(12)]
        self.write("reviewer", "PASS", FIRST, excused=[*rows, CAP])
        brief = self.brief()
        self.assertIn(CAP["does"], brief)
        self.assertIn("the log line 8 is long", brief)
        self.assertNotIn("the log line 9 is long", brief)
        self.assertIn(f"- 3 more in full: read {self.report}\n", brief)
        self.write("reviewer", "PASS", FIRST, excused=[{**CAP, "does": "the log line is long " * 1000}])
        self.assertLess(len(excused.facts(str(self.stage), "L430")), 6500)

    def test_the_field_is_read_from_the_status_block_alone(self):
        text = "VERDICT: PASS\nexcused: nothing\n" + status_fence({"verdict": "PASS"})
        (self.stage / "task-4.md").write_text(task(FIRST), encoding="utf-8")
        self.assertIn("is missing", excused.fault(str(self.report), "task-4", "reviewer", "PASS", text))


if __name__ == "__main__":
    unittest.main()
