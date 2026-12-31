"""cs-report write: the report text it renders, what it refuses, the file it may write, and who may run it."""

import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cs_report
from pipeline import worktree
from pipeline.backlog_file import backlog_store
from pipeline.configuration import (
    AGENTS_DIR,
    BASH_ALLOW,
    ENV_AGENT_KIND,
    ENV_PIPELINE_PROJECT,
    ENV_REPORT_FILE,
    ENV_REPORT_STEP,
    FIX_CAUSES,
    PLAN_REVIEW_REPORT_FILE,
    REAUDIT_OLDER_HEADING,
    REPORT_WRITE_CMD,
    report_input_path,
)
from pipeline.configuration.entry_flow import OFF_ENTRY_HEADING, PAIRS_STEP
from pipeline.configuration.status_marks import STATUS_FENCE
from pipeline.configuration.verdicts import AUDITORS, EXAMINER, ROLES, SCRIPT
from pipeline.entry_probe import card_of
from pipeline.examiner import judge
from pipeline.fixer_report import FixHeader, parse_header, report_decision, report_files, report_root_cause
from pipeline.report_write import ReportError, fix_report, task_report
from pipeline.verdicts import status_block, unchecked_of, verdict
from tests.support.tmpdirs import tracked_mkdtemp

NIT = {"severity": "nit", "file": "a.py", "line": 3, "text": "name"}
WRONG = {**NIT, "severity": "wrong"}
FIX = {"ask id": "a2", "step": "merge", "cause": "code", "status": "fixed", "proof command": "cs-qrun -- true", "root cause": "fixed"}


def _input(body="", **fields):
    return json.dumps(fields) + "\n" + body


class TaskReportTest(unittest.TestCase):
    def _refused(self, raw, role, pattern):
        with self.assertRaisesRegex(ReportError, pattern):
            task_report(raw, role)

    def test_report_holds_verdict_line_body_and_block_the_driver_reads(self):
        text = task_report(_input("wrong 0, risky 0, nit 1\nit's `$(x)`", verdict="PASS", findings=[NIT], unchecked=["the UI"]), "reviewer")
        self.assertTrue(text.startswith("VERDICT: PASS\nwrong 0, risky 0, nit 1\nit's `$(x)`\n"))
        self.assertEqual(verdict("reviewer", text)[0], "PASS")
        self.assertEqual((status_block(text) or {})["findings"], [NIT])
        self.assertEqual(unchecked_of(text), ["the UI"])

    def test_refuses_input_that_does_not_start_with_an_object(self):
        for raw in ("", "VERDICT: PASS", "[]", '{"verdict": '):
            with self.subTest(raw=raw):
                self._refused(raw, "dev", "one JSON object")

    def test_refuses_an_unknown_field(self):
        self._refused(_input(verdict="DONE", marks={}), "dev", "unknown field marks")
        self._refused(_input(verdict="DONE", findings_error=""), "dev", "unknown field findings_error")

    def test_refuses_a_verdict_the_role_may_not_use(self):
        self._refused(_input(verdict="PASS"), "dev", "'PASS' is not one of DONE, ESCALATE, BLOCKED")
        self._refused(_input(), "dev", "None is not one of")

    def test_refuses_a_field_the_reader_would_drop(self):
        for field in ({"counts": {"wrong": "1"}}, {"plan_gap": {"cause": "missing"}}, {"exact_fix": "yes"}, {"gap_tasks": "2"}):
            with self.subTest(field=field):
                self._refused(_input(verdict="DONE", **field), "dev", f"wrong type or shape: {next(iter(field))}")
        self._refused(_input(verdict="PASS", unchecked="the UI"), "reviewer", "unchecked takes a list")

    def test_refuses_a_malformed_finding_and_counts_without_findings(self):
        self._refused(_input(verdict="FAIL", findings=[{**WRONG, "line": "3"}]), "reviewer", "finding file, line or text")
        self._refused(_input(verdict="PASS", counts={"wrong": 0, "risky": 0, "nit": 1}), "reviewer", "no findings list")

    def test_refuses_a_verdict_the_driver_would_read_otherwise(self):
        self._refused(_input("x", verdict="PASS", findings=[WRONG]), "reviewer", "reads this PASS report as FAIL")
        self._refused(_input("- nit: x", verdict="FAIL", findings=[NIT]), "reviewer", "reads this FAIL report as PASS")

    def test_refuses_a_fail_or_escalate_the_dev_cannot_act_on(self):
        self._refused(_input(verdict="FAIL", findings=[WRONG]), "reviewer", "needs its finding in the text")
        self._refused(_input("not sure", verdict="ESCALATE"), "reviewer", "needs its finding in the text")

    def test_refuses_a_second_verdict_or_block_in_the_body(self):
        self._refused(_input("VERDICT: BLOCKED\nx", verdict="DONE"), "dev", "leave the VERDICT line out")
        self._refused(_input(f"x\n```{STATUS_FENCE}\n{{}}\n```", verdict="DONE"), "dev", "status block of its own")
        self.assertIn("VERDICT: DONE", task_report(_input("VERDICT: DONE\nx", verdict="DONE"), "dev"))

    def test_a_role_with_no_word_list_may_use_every_verdict_word(self):
        self.assertTrue(task_report(_input("GAP: x", verdict="FAIL", gap_tasks=1)).startswith("VERDICT: FAIL\nGAP: x\n"))
        self._refused(_input(verdict="GOOD"), "", "'GOOD' is not one of")


FAULT = {"id": "E1", "severity": "high", "how": "ran", "scope": "entry", "new": True, "kind": "code", "text": "save: a cut, row 3 kept, lost"}
EXAM = {"status": "met", "unchecked": [], "findings": []}


class ExaminerReportTest(unittest.TestCase):
    STEP = "audit-exam-L7"

    def _report(self, word, step=STEP, **exam):
        return task_report(_input("# examiner, b (abcdef1)\n- a cut: ran", verdict=word, examination={**EXAM, **exam}), EXAMINER, step)

    def _refused(self, pattern, word="CLEAN", step=STEP, **exam):
        with self.assertRaisesRegex(ReportError, pattern):
            self._report(word, step, **exam)

    def test_an_examination_the_judge_takes_is_written(self):
        for word, exam in (("CLEAN", {}), ("FIXES", {"status": "partly met", "findings": [FAULT]}), ("CLEAN", {"unchecked": ["no compiler"]})):
            with self.subTest(word=word, exam=exam):
                text = self._report(word, **exam)
                self.assertNotEqual(judge(self.STEP, text, word, "").verdict, "BLOCKED")

    def test_a_wrong_field_is_named(self):
        self._refused("examination.status is one of met, partly met", status="fine")
        self._refused("examination.unchecked takes a list of texts", unchecked="none")
        self._refused("examination.unchecked_ran takes a list of texts", unchecked_ran=[1])
        self._refused("examination.findings takes a list", findings="none")
        self._refused(r"examination.findings\[1\].how is one of ran, read", findings=[{**FAULT, "new": False}, {**FAULT, "how": "seen"}])
        self._refused(r"examination.findings\[0\].new is true or false", findings=[{**FAULT, "new": "yes"}])
        self._refused(r"examination.findings\[0\].text takes a text", findings=[{**FAULT, "text": " "}])
        self._refused("examination.pairs takes a list of texts", step=PAIRS_STEP, pairs="L7+L8")
        with self.assertRaisesRegex(ReportError, "the field examination is missing"):
            task_report(_input("x", verdict="CLEAN"), EXAMINER, self.STEP)

    def test_a_verdict_the_judge_would_change_is_refused(self):
        self._refused("reads this CLEAN report as FIXES", findings=[FAULT])
        self._refused("no proof", word="FIXES", status="not met")
        self._refused("no proof", status="partly met")
        self._refused("examination.pairs", step=PAIRS_STEP)

    def test_an_examiner_on_a_request_needs_no_examination(self):
        self.assertIn("VERDICT: CLEAN", task_report(_input("x", verdict="CLEAN"), EXAMINER))


class AuditFindingsTest(unittest.TestCase):
    """An auditor lists each blocking finding by id, and a re-audit answers each one it was asked about."""

    ASKED = [{"id": name, "audit": "audit-sec", "severity": "wrong", "place": "a.py:3", "text": "x"} for name in ("S1", "S2")]
    BY_ID = {**WRONG, "id": "S1"}

    def _report(self, word, *found, step="audit-sec", asked=None, **keys):
        return task_report(_input("a.py:3 x", verdict=word, findings=list(found), **keys), "sec-auditor", step, asked)

    def _refused(self, pattern, word, *found, **keys):
        with self.assertRaisesRegex(ReportError, pattern):
            self._report(word, *found, **keys)

    def _answers(self, **words):
        return [{"id": name, "answer": word.replace("_", " "), "reason": "seen"} for name, word in words.items()]

    def test_a_fixes_without_a_blocking_finding_by_id_is_refused(self):
        self._refused("needs each blocker", "FIXES")
        self._refused("needs each blocker", "FIXES", NIT)
        self._refused('needs an "id"', "FIXES", WRONG)
        self._refused('needs an "id"', "FIXES", {**WRONG, "id": "S 1"})
        self._refused("two blocking findings", "FIXES", self.BY_ID, self.BY_ID)
        self.assertIn("VERDICT: FIXES", self._report("FIXES", self.BY_ID, NIT))

    def test_a_clean_over_a_blocking_finding_is_refused(self):
        self._refused("reads this CLEAN report as FIXES", "CLEAN", self.BY_ID)
        self.assertIn("VERDICT: CLEAN", self._report("CLEAN", NIT))

    def test_a_re_audit_answers_every_earlier_finding(self):
        keys = {"step": "audit-sec-2", "asked": self.ASKED}
        self._refused("answers no S2", "CLEAN", earlier=self._answers(S1="fixed"), **keys)
        self._refused("S2 is still open", "CLEAN", earlier=self._answers(S1="fixed", S2="open"), **keys)
        self._refused("earlier takes a list of", "CLEAN", earlier=[{"id": "S1", "answer": "done", "reason": "x"}], **keys)
        self._refused("earlier takes a list of", "CLEAN", earlier=[{"id": "S1", "answer": "fixed"}], **keys)
        self.assertIn("VERDICT: CLEAN", self._report("CLEAN", earlier=self._answers(S1="fixed", S2="wrong_finding"), **keys))
        self.assertIn("VERDICT: FIXES", self._report("FIXES", earlier=self._answers(S1="fixed", S2="open"), **keys))

    def _text(self, word, text, *found, **keys):
        return task_report(_input(f"a.py:3 x\n{text}", verdict=word, findings=list(found), **keys), "sec-auditor", "audit-sec")

    def test_a_text_line_with_a_blocking_rank_needs_its_finding_in_the_list(self):
        lines = (
            "S1 blocker: SQL injection",
            "- S1 high blocker: SQL injection",
            "**S1. SQL injection.** (wrong)",
            "| S1 | critical | a.py:3 | SQL injection |",
            "### S1 should-fix: SQL injection",
            "## High\n- S1: SQL injection",
            "1. medium: SQL injection",
        )
        for line in lines:
            for found in ([], [{**NIT, "id": "S1"}]):
                with self.subTest(line=line, found=found), self.assertRaisesRegex(ReportError, "ranks .* as blocking"):
                    self._text("CLEAN", line, *found)
        with self.assertRaisesRegex(ReportError, "ranks .*S2"):
            self._text("FIXES", "- S1 high: a\n- S2 high: b", self.BY_ID)
        with self.assertRaisesRegex(ReportError, "ranks .*S1"):
            self._text("ESCALATE", "- S1 high: a.py:3 a")

    def test_counts_prose_notes_and_sections_that_never_block_are_no_finding(self):
        lines = (
            "blocker 0, should-fix 0, nit 2",
            "- blocker: 0",
            "- high: none",
            "| high | 0 |",
            "## Blockers\nnone\n## Nits\n- S3: a name",
            "### should-fix\nnone. The last one is fixed:\n- the guide names the option",
            "- high-risk seams were read",
            "- high: the token was logged, fixed in abc123",
            "- S9 medium: the token was logged. FIXED in 9fd096d1.",
            "- High: no findings",
            "- High: no open findings.",
            "```\n- high: a sample line\n```",
            "- N1 nit: the wrong word in a comment",
            "- No blocker: the gate holds",
            f"{REAUDIT_OLDER_HEADING}\n- S7 high: an old fault",
            f"{OFF_ENTRY_HEADING}\n- S8 medium: elsewhere",
            "the high contrast theme: fine",
        )
        for line in lines:
            with self.subTest(line=line):
                self.assertIn("VERDICT: CLEAN", self._text("CLEAN", line))
        closed = self._answers(S1="fixed")
        self.assertIn("VERDICT: CLEAN", self._text("CLEAN", "- S1 high: now escaped", earlier=closed))
        self.assertIn("VERDICT: FIXES", self._text("FIXES", "- S1 high: SQL injection", self.BY_ID))

    def test_a_line_that_leaves_something_open_is_a_finding(self):
        lines = (
            "- high: the token is logged, not fixed in abc123",
            "- high: fixed in abc123 but the second entry point still logs it",
            "- high: no findings list is checked before the merge",
            "```\n- high: a fence nobody closed",
        )
        for line in lines:
            with self.subTest(line=line), self.assertRaisesRegex(ReportError, "ranks .* as blocking"):
                self._text("CLEAN", line)

    def test_an_id_the_list_calls_inherited_is_listed(self):
        text = "- S1 high: an old fault"
        self.assertIn("VERDICT: CLEAN", self._text("CLEAN", text, {**NIT, "id": "S1", "severity": "inherited"}))

    def test_the_refusal_says_how_to_clear_a_line_that_is_no_finding(self):
        with self.assertRaisesRegex(ReportError, "if it is no open finding, reword the line so that it does not start with a rank"):
            self._text("CLEAN", "- high: the seams were read")

    def test_no_refusal_tells_the_auditor_which_verdict_is_easier(self):
        with self.assertRaises(ReportError) as refused:
            self._report("FIXES")
        self.assertNotIn("CLEAN", str(refused.exception))

    def test_a_blocked_audit_needs_no_answers(self):
        self.assertIn("VERDICT: BLOCKED", self._report("BLOCKED", step="audit-sec-2", asked=self.ASKED))

    def test_a_fix_plan_drops_only_a_finding_of_its_round_with_a_reason(self):
        for rows, pattern in (([{"id": "audit-sec/S9", "reason": "x"}], "no finding of this plan: audit-sec/S9"), ([{"id": "S1"}], "dropped takes a list of")):
            with self.subTest(rows=rows), self.assertRaisesRegex(ReportError, pattern):
                task_report(_input("x", verdict="DONE", dropped=rows), "architect", "fix-plan-1", self.ASKED)
        text = task_report(_input("x", verdict="DONE", dropped=[{"id": "audit-sec/S1", "reason": "x"}]), "architect", "fix-plan-1", self.ASKED)
        self.assertIn('"dropped"', text)

    def test_the_command_reads_what_the_session_was_asked_from_the_stage_log(self):
        root = Path(tracked_mkdtemp())
        path = root / ".work" / "s" / "reports" / "report-a7.md"
        path.parent.mkdir(parents=True)
        event = {"ev": "dispatch", "id": "a7", "task": "audit-sec-2", "findings_asked": self.ASKED}
        (root / ".work" / "s" / "orch.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")
        source = Path(report_input_path(str(path)))
        source.write_text(_input("all good", verdict="CLEAN"), encoding="utf-8")
        env = {ENV_AGENT_KIND: "sec-auditor", ENV_REPORT_FILE: str(path), ENV_REPORT_STEP: "audit-sec-2"}
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(cs_report.main(["write"], env, root), 1)
        self.assertIn("answers no S1, S2", err.getvalue())
        self.assertFalse(path.exists())


CARD = {
    "Reproduction": ["python3 -I x.py: 1 row of 3 [ran]"],
    "Scenarios": ["a cut after row 2: rows 1 and 2 stay", "no row: an empty file"],
    "Seams": ["report.py read_rows drops an open row"],
    "Decisions": ["keep the open row [ran]", "flush after each row"],
}


class CardReportTest(unittest.TestCase):
    def _report(self, body="", research=None, **change):
        card = {name: points for name, points in {**CARD, **change}.items() if points is not None}
        extra = {} if research is None else {"research": research}
        return task_report(_input(body, verdict="DONE", card=card, **extra), EXAMINER, "probe-L7")

    def test_the_card_of_the_report_holds_each_point(self):
        text = self._report(research=True)
        self.assertTrue(text.startswith("VERDICT: DONE\n"))
        card = card_of(text)
        self.assertTrue(card.startswith("Status: research\n"))
        self.assertIn("## Scenarios\n- a cut after row 2: rows 1 and 2 stay\n- no row: an empty file\n", card)
        self.assertIn("- flush after each row [not checked]", card)
        self.assertNotIn("Status: research", card_of(self._report()))

    def test_a_card_the_reader_would_not_take_is_refused(self):
        for pattern, change in (
            ("card.Seams is missing", {"Seams": None}),
            ("card.Seams takes a list of texts", {"Seams": "report.py"}),
            ("card.Seams takes a list of texts", {"Seams": []}),
            ("unknown section Notes; the sections are Intent, Reproduction", {"Notes": ["x"]}),
            ("card.Seams holds a heading", {"Seams": ["x\n## Scenarios\ny"]}),
        ):
            with self.subTest(pattern=pattern, change=change), self.assertRaisesRegex(ReportError, pattern):
                self._report(**change)

    def test_text_outside_the_card_and_other_fields_are_refused(self):
        with self.assertRaisesRegex(ReportError, "belongs in the card"):
            self._report("one more seam")
        with self.assertRaisesRegex(ReportError, "research takes true or false"):
            self._report(research="yes")
        for raw, pattern in ((_input(verdict="DONE"), "the field card is missing"), (_input(verdict="CLEAN", card=CARD), "is not one of DONE")):
            with self.subTest(pattern=pattern), self.assertRaisesRegex(ReportError, pattern):
                task_report(raw, EXAMINER, "probe-L7")


class FixReportTest(unittest.TestCase):
    def _refused(self, pattern, **change):
        with self.assertRaisesRegex(ReportError, pattern):
            fix_report(json.dumps({k: v for k, v in {**FIX, **change}.items() if v is not None}) + "\nbody")

    def test_header_reads_back(self):
        text = fix_report(
            _input("what I did", **{**FIX, "status": "needs-owner", "files": ["a.py", "b c.py"], "decision": "A or B?", "root cause": "task L3 in the project"})
        )
        self.assertEqual(parse_header(text), FixHeader("a2", "merge", "code", "needs-owner", "cs-qrun -- true"))
        self.assertEqual((report_files(text), report_decision(text)), (["a.py", "b c.py"], "A or B?"))
        self.assertTrue(text.endswith("\n\nwhat I did\n"))

    def test_no_changed_file_leaves_the_files_line_out(self):
        self.assertNotIn("files:", fix_report(_input(**FIX, files=[])))

    def test_refusals_name_the_field(self):
        self._refused("missing field step", step=None)
        self._refused("unknown field note", note="x")
        self._refused(f"cause is one of {FIX_CAUSES[0]}", cause="magic")
        self._refused("status is one of", status="done")
        self._refused("proof command takes one line", **{"proof command": "a\nb"})
        self._refused("files takes a list", files="a.py")
        self._refused("a path may not hold", files=["a,b.py"])
        self._refused("needs the field decision", status="needs-owner")

    def test_a_report_says_what_became_of_the_root_cause(self):
        self._refused("missing field root cause", **{"root cause": None})
        self._refused("root cause is one of: fixed; task <id> in the project", **{"root cause": "worked around"})
        self._refused("status partial leaves work open", status="partial")
        self._refused("root cause is one of", **{"root cause": "no task: "})
        no_task = "no task: the pipeline project is not known here"
        self.assertEqual(report_root_cause(fix_report(_input(**{**FIX, "root cause": no_task}))), no_task)
        self.assertIn("\nroot cause: task L9 in the pipeline project\n", fix_report(_input(**{**FIX, "root cause": "task L9 in the pipeline project"})))


class CommandTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tracked_mkdtemp()).resolve()
        self.reports = self.root / ".work" / "s" / "reports"
        self.reports.mkdir(parents=True)
        self.own = self.reports / "report-a1.md"

    def _call(self, *args, **environ):
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = cs_report.main(["write", *args], environ, self.root)
        return code, err.getvalue()

    def _run(self, raw, *args, **environ):
        """The two steps of an agent: the input file beside the report, then the command."""
        report = self.root / (args[1] if args else environ.get(ENV_REPORT_FILE, "none.md"))
        source = Path(report_input_path(os.path.realpath(report)))
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(raw, encoding="utf-8")
        self.addCleanup(source.unlink, missing_ok=True)
        return self._call(*args, **environ)

    def _session(self, role):
        return {ENV_AGENT_KIND: role, ENV_REPORT_FILE: str(self.own)}

    def test_a_session_writes_its_own_report_without_naming_it(self):
        self.assertEqual(self._run(_input("x", verdict="DONE"), **self._session("dev")), (0, ""))
        self.assertTrue(self.own.read_text(encoding="utf-8").startswith("VERDICT: DONE\nx\n"))

    def test_a_refused_report_writes_nothing(self):
        code, err = self._run(_input("x", verdict="PASS"), **self._session("dev"))
        self.assertEqual((code, self.own.exists()), (1, False))
        self.assertIn("report not written: verdict 'PASS' is not one of", err)

    def _dev_task(self, done, test_file="", committed=True):
        """A dev session on task t1, whose brief asks DONE; TEST_FILE is new in its job worktree."""
        stage = self.reports.parent
        (stage / "t1.md").write_text(f"# t\nDone: C1: it works\n{done}\nTest: true\n", encoding="utf-8")
        if test_file:
            git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
            (self.root / "pipeline.json").write_text('{"worktrees": true}', encoding="utf-8")
            for command in (["init", "-q", "-b", "stage/s"], ["add", "pipeline.json"], ["commit", "-q", "-m", "base"]):
                subprocess.run([*git, *command], cwd=self.root, check=True)
            job = worktree.create(str(self.root), "s", "t1")["root"]
            Path(job, test_file).write_text("x = 1\n", encoding="utf-8")
            for command in (["add", "-A"], ["commit", "-q", "-m", "work"]) if committed else ():
                subprocess.run([*git, *command], cwd=job, check=True)
        return {**self._session("dev"), ENV_REPORT_STEP: "t1"}

    def test_a_dev_report_without_a_line_its_task_asks_is_refused_and_names_it(self):
        env = self._dev_task("C2: mutation: skip the rule\nC3: madge clean")
        code, err = self._run(_input("C1 done", verdict="DONE"), **env)
        self.assertEqual((code, self.own.exists()), (1, False))
        self.assertIn("the Done line names madge; the report has no madge output", err)
        self.assertIn("the report names none (`mutation: <what was changed>`)", err)
        self.assertEqual(self._run(_input("C1 done\nmadge: 0 cycles\nmutation: skipped the rule, red", verdict="DONE"), **env), (0, ""))

    def test_a_changed_test_of_the_job_asks_for_the_mutation_line(self):
        self._asks_mutation("test_a.py", committed=True)

    def test_a_changed_test_not_committed_yet_asks_for_the_mutation_line(self):
        self._asks_mutation("a.test.ts", committed=False)

    def _asks_mutation(self, name, committed):
        env = self._dev_task("C2: x", name, committed)
        code, err = self._run(_input("C1 done", verdict="DONE"), **env)
        self.assertEqual(code, 1)
        self.assertIn(f"a changed test ({name}); the report names none", err)
        self.assertEqual(self._run(_input("mutation: none", verdict="DONE"), **env), (0, ""))

    def test_a_broken_project_file_is_named_and_a_blocked_report_still_passes(self):
        env = self._dev_task("C2: x")
        for path, text in (("pipeline.json", "{"), (".wt/s/manifest.json", "{")):
            with self.subTest(path=path):
                (self.root / "pipeline.json").write_text('{"worktrees": true}', encoding="utf-8")
                (self.root / path).parent.mkdir(parents=True, exist_ok=True)
                (self.root / path).write_text(text, encoding="utf-8")
                code, err = self._run(_input("C1 done", verdict="DONE"), **env)
                self.assertEqual((code, self.own.exists()), (1, False))
                self.assertRegex(err, f"^report not written: the project's pipeline files are broken.*{os.path.basename(path)}.*Report BLOCKED")
        self.assertEqual(self._run(_input("pipeline.json is broken", verdict="BLOCKED"), **env), (0, ""))

    def test_a_mutation_an_earlier_report_of_the_task_names_counts(self):
        env = self._dev_task("C2: mutation: skip the rule")
        earlier = self.reports / "report-a0.md"
        earlier.write_text("VERDICT: DONE\nmutation: skipped the rule, red\n", encoding="utf-8")
        for task, code in (("t2", 1), ("t1", 0)):
            row = {"ev": "report", "id": "a0", "task": task, "role": "dev", "verdict": "DONE", "file": str(earlier)}
            (self.reports.parent / "orch.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
            with self.subTest(task=task):
                self.assertEqual(self._run(_input("C1 done", verdict="DONE"), **env)[0], code)

    def test_only_a_done_of_a_dev_is_checked_against_the_task(self):
        env = self._dev_task("C2: mutation: skip the rule")
        for role, word in (("dev", "BLOCKED"), ("dev", "ESCALATE"), ("reviewer", "PASS")):
            with self.subTest(role=role, verdict=word):
                self.assertEqual(self._run(_input("needs a key", verdict=word), **{**env, ENV_AGENT_KIND: role}), (0, ""))

    def test_text_a_shell_check_would_refuse_reaches_the_report_unchanged(self):
        hostile = "{\"a\": 1} {'b': 2} `ls` $(id) ${HOME} it's\n# head\n\\ \\\n> /etc/x < y && z | w; <<'REPORT_END'\nREPORT_END\n\"open"
        finding = {**NIT, "text": hostile}
        self.assertEqual(self._run(_input(hostile, verdict="PASS", findings=[finding]), **self._session("reviewer")), (0, ""))
        text = self.own.read_text(encoding="utf-8")
        self.assertIn(hostile, text)
        self.assertEqual((status_block(text) or {})["findings"], [finding])

    def test_the_input_file_goes_with_the_written_report_and_stays_for_a_correction(self):
        source = Path(report_input_path(str(self.own)))
        self._run(_input("x", verdict="PASS"), **self._session("dev"))
        self.assertTrue(source.exists())
        self._run(_input("x", verdict="DONE"), **self._session("dev"))
        self.assertEqual(list(self.reports.iterdir()), [self.own])

    def test_a_missing_input_file_is_named(self):
        code, err = self._call(**self._session("dev"))
        self.assertEqual((code, self.own.exists()), (1, False))
        self.assertIn(f"write the fields and the text to {report_input_path(str(self.own))} first", err)

    def test_input_that_is_not_utf8_is_refused_with_the_reason(self):
        Path(report_input_path(str(self.own))).write_bytes(b'{"verdict": "DONE"}\nbad \xff byte')
        for locale in ("C", "C.UTF-8"):  # the locale must not decide how a bad byte is read
            with self.subTest(locale=locale):
                done = subprocess.run(
                    [sys.executable, "-I", cs_report.__file__, "write"],
                    env={**os.environ, **self._session("dev"), "LC_ALL": locale},
                    capture_output=True,
                    check=False,
                    timeout=60,
                )
                self.assertEqual((done.returncode, self.own.exists()), (1, False))
                self.assertTrue(done.stderr.startswith(b"report not written: the input is not UTF-8"), done.stderr)

    def test_a_fix_report_may_not_name_a_task_no_backlog_has(self):
        pipeline = Path(tracked_mkdtemp())
        for repo in (self.root, pipeline):
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
        entry_id = backlog_store(self.root, {}).add(kind="bug", problem="Gate hangs", done="it ends", src=()).id
        env = {ENV_PIPELINE_PROJECT: str(pipeline)}
        path = ".work/s/fixes/fix-a2.md"
        (self.root / path).parent.mkdir()
        for cause, code in ((f"task {entry_id} in the pipeline project", 1), ("task L99 in the project", 1), (f"task {entry_id} in the project", 0)):
            with self.subTest(cause=cause):
                done, err = self._run(json.dumps({**FIX, "root cause": cause}), "--report", path, **env)
                self.assertEqual((done, "no backlog entry" in err, (self.root / path).exists()), (code, code == 1, code == 0))

    def test_a_session_may_not_write_another_report(self):
        other = self.reports / "report-a2.md"
        code, err = self._run(_input("x", verdict="DONE"), "--report", str(other), **self._session("dev"))
        self.assertEqual((code, other.exists(), self.own.exists()), (1, False, False))
        self.assertIn("its own report only", err)

    def test_every_role_writes_its_own_report_and_no_other_file(self):
        for role, (words, _) in ROLES.items():
            if role == SCRIPT:
                continue
            with self.subTest(role=role):
                raw = _input("x", verdict=words[0])
                self.assertEqual(self._run(raw, **self._session(role)), (0, ""))
                self.own.unlink()
                for other in (self.reports / "report-a2.md", self.root / ".work" / "s" / "audits" / "audit-sec.md", self.root / "a.py"):
                    self.assertEqual((self._run(raw, "--report", str(other), **self._session(role))[0], other.exists()), (1, False))

    def test_a_role_session_without_a_report_of_its_own_writes_none(self):
        path = self.reports / "report-a1.md"
        code, err = self._run(_input("x", verdict="PASS"), "--report", str(path), **{ENV_AGENT_KIND: "tester"})
        self.assertEqual((code, path.exists()), (1, False))
        self.assertIn("this tester session has no report file", err)

    def test_the_step_of_the_session_picks_the_readers(self):
        code, err = self._run(_input("x", verdict="CLEAN"), **self._session(EXAMINER), **{ENV_REPORT_STEP: "audit-exam-L7"})
        self.assertEqual((code, "examination is missing" in err), (1, True))

    def test_a_session_with_no_report_of_its_own_writes_report_files_only(self):
        (self.root / ".work" / "s" / "fixes").mkdir()
        (self.root / "link.md").symlink_to(self.root / "x.md")
        fix = json.dumps(FIX)
        plan = _input(verdict="DONE")
        for path, raw, code in (
            (".work/s/fixes/fix-a2.md", fix, 0),
            (f".work/s/{PLAN_REVIEW_REPORT_FILE}", plan, 0),
            (".work/s/reports/report-a3.md", plan, 0),
            (".work/s/TASKS.md", plan, 1),
            (".work/s/reports/../TASKS.md", plan, 1),
            (PLAN_REVIEW_REPORT_FILE, plan, 1),
            ("link.md", plan, 1),
        ):
            with self.subTest(path=path):
                self.assertEqual(self._run(raw, "--report", path)[0], code)
                self.assertEqual((self.root / path).exists(), code == 0)
        self.assertEqual(self._run(plan)[0], 1)


class PermissionTest(unittest.TestCase):
    def test_only_the_write_call_is_allowed(self):
        name = REPORT_WRITE_CMD.split()[0]
        self.assertEqual([p for p in BASH_ALLOW if p.split()[0] == name], [REPORT_WRITE_CMD, f"{REPORT_WRITE_CMD} *"])

    def test_every_agent_can_run_the_command(self):
        files = sorted(Path(AGENTS_DIR).glob("*.md"))
        self.assertLess(set(AUDITORS), {path.stem for path in files})
        for path in files:
            with self.subTest(agent=path.stem):
                tools = next(line for line in path.read_text(encoding="utf-8").split("---")[1].splitlines() if line.startswith("tools:"))
                self.assertIn("Bash", tools.removeprefix("tools:").replace(" ", "").split(","))


if __name__ == "__main__":
    unittest.main()
