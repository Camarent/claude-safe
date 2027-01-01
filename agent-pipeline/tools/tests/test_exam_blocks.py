"""The report of each entry of an examiner session (exam_blocks, `cs-report write`), and the numbers of the triage over stored stages."""

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cs_report
from pipeline import exam_blocks
from pipeline.configuration import BLOCKED, DONE, ENV_AGENT_KIND, ENV_REPORT_FILE, ENV_REPORT_STEP, report_input_path
from pipeline.configuration.exam_batches import EXAM_LOOKS_KEY, EXAM_TRIAGE_KEY
from pipeline.configuration.step_texts import EXAM_UNPROVEN_REASON
from retro import exam_triage_numbers, run_numbers
from tests.support.entry_stage import FAULT
from tests.support.tmpdirs import tracked_mkdtemp

ONE, TWO = "audit-exam-L7", "audit-exam-L8"


class WriteTest(unittest.TestCase):
    def setUp(self):
        self.d = Path(tracked_mkdtemp()).resolve()
        self.stage = self.d / ".work" / "s"
        (self.stage / "reports").mkdir(parents=True)
        self.report = self.stage / "reports" / "report-a1.md"
        self.session({ONE: [], TWO: []})

    def session(self, looks):
        event = {"ev": "dispatch", "id": "a1", "task": "exam-s1", "role": "examiner", EXAM_LOOKS_KEY: looks}
        (self.stage / "orch.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")

    def write(self, entry=None, *findings, word="CLEAN", status="met", **fields):
        exam = {"status": status, "findings": list(findings), "unchecked": []}
        named = {} if entry is None else {"entry": entry}
        raw = json.dumps({"verdict": word, "examination": exam, **named, **fields}) + "\n# examiner, b (abcdef1)\n- cut: ran"
        Path(report_input_path(str(self.report))).write_text(raw, encoding="utf-8")
        env = {ENV_AGENT_KIND: "examiner", ENV_REPORT_FILE: str(self.report), ENV_REPORT_STEP: "exam-s1"}
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cs_report.main(["write"], env, self.d)
        return code, out.getvalue() + err.getvalue()

    def block(self, look):
        return Path(exam_blocks.block_path(str(self.stage), "a1", look))

    def test_each_entry_gets_its_own_report_and_the_session_ends_with_the_last(self):
        """The driver closes a session once its report file says a verdict, so that file may not stand there before the last entry."""
        code, said = self.write("L8")
        self.assertEqual((code, self.report.exists(), self.block(TWO).is_file(), self.block(ONE).exists()), (0, False, True, False))
        self.assertIn("Left in this session: L7", said)
        self.assertEqual(self.write("L7")[0], 0)
        self.assertIn("VERDICT: DONE\n# examiner: 2 of 2 entries examined\n", self.report.read_text(encoding="utf-8"))
        self.assertNotIn('"entry"', self.block(ONE).read_text(encoding="utf-8"))

    def test_a_report_on_no_entry_of_the_session_is_refused_and_names_them(self):
        for entry in (None, "L9", "audit-exam-L7", ["L7"], ""):
            with self.subTest(entry):
                code, said = self.write(entry)
                self.assertEqual(code, 1)
                self.assertIn("name the one entry this report is about, of L7, L8", said)
        self.assertEqual(sorted(p.name for p in (self.stage / "reports").iterdir()), ["report-a1.md.in"])

    def test_a_session_with_one_entry_need_not_name_it(self):
        self.session({ONE: []})
        self.assertEqual(self.write()[0], 0)
        self.assertTrue(self.block(ONE).is_file())
        self.assertTrue(self.report.is_file())

    def test_a_fault_needs_the_script_of_its_own_entry(self):
        script = self.stage / "exam" / "L7" / "E1.sh"
        script.parent.mkdir(parents=True)
        script.write_text("#!/bin/sh\necho 'FAULT: x'\nexit 1\n", encoding="utf-8")
        code, said = self.write("L8", FAULT, word="FIXES", status="partly met")
        self.assertEqual((code, self.block(TWO).exists()), (1, False))
        self.assertIn("exam/L8/E1.<extension>", said)
        self.assertEqual(self.write("L7", FAULT, word="FIXES", status="partly met")[0], 0)

    def test_an_entry_answers_its_own_earlier_findings_only(self):
        row = {"id": "E1", "audit": ONE, "severity": "high", "place": "", "text": "x"}
        self.session({ONE: [row], TWO: []})
        self.assertEqual(self.write("L8")[0], 0)
        code, said = self.write("L7")
        self.assertEqual(code, 1, said)
        self.assertIn("E1", said)
        self.assertEqual(self.write("L7", earlier=[{"id": "E1", "answer": "fixed", "reason": "ran"}])[0], 0)

    def test_the_result_of_a_session_comes_from_its_reports_and_not_from_its_words(self):
        event = {"id": "a1", EXAM_LOOKS_KEY: {ONE: [], TWO: []}}
        self.assertEqual(exam_blocks.session_result(str(self.stage), event), (BLOCKED, EXAM_UNPROVEN_REASON))
        self.write("L8")
        self.assertEqual(exam_blocks.session_result(str(self.stage), event), (DONE, "1 of 2 entries examined; not examined: L7"))

    def test_a_block_that_is_gone_is_no_report(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(exam_blocks.main(["--report", str(self.report), "--block", str(self.block(ONE))]), 1)


class TriageNumbersTest(unittest.TestCase):
    def setUp(self):
        self.work = Path(tracked_mkdtemp())

    def stage(self, name, *events):
        folder = self.work / name
        folder.mkdir(parents=True)
        rows = [{"ev": "report", "role": "examiner", "task": task, "verdict": word, **({EXAM_TRIAGE_KEY: row} if row else {})} for task, word, row in events]
        (folder / "orch.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    def shown(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(run_numbers.main(["--triage", str(self.work)]), 0)
        return out.getvalue()

    def test_it_counts_the_classes_over_all_stages_and_names_each_light_entry_with_a_fault(self):
        light, deep = {"class": "light", "facts": []}, {"class": "deep", "facts": ["size"]}
        self.stage("a", (ONE, "CLEAN", light), (TWO, "FIXES", deep), (TWO + "-2", "FIXES", None))
        self.stage("b/phases/02-x", (ONE, "FIXES", light), (ONE, "CLEAN", light))  # a repeat of the look does not hide its first result
        self.stage("old", (ONE, "FIXES", None))
        said = self.shown()
        for line in (
            "light: 2 entries, 1 with a blocking finding",
            "deep: 1 entries, 1 with a blocking finding",
            "light and blocking: L7 in b/phases/02-x",
            "fact `size`: 1 entries, 1 blocking",
            "without a class (examined before triage): 1 entries, 1 blocking",
            "22 more entries",
        ):
            self.assertIn(line, said)
        self.assertEqual(said.count("light and blocking"), 1)

    def test_enough_entries_are_said_so(self):
        for n in range(exam_triage_numbers.TRIAGE_ENOUGH):
            self.stage(f"s{n}", (ONE, "CLEAN", {"class": "light", "facts": []}))
        self.assertIn("enough entries", self.shown())


if __name__ == "__main__":
    unittest.main()
