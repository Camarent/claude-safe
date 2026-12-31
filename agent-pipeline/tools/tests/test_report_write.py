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
from pipeline.backlog_file import backlog_store
from pipeline.configuration import (
    AGENTS_DIR,
    BASH_ALLOW,
    ENV_AGENT_KIND,
    ENV_PIPELINE_PROJECT,
    ENV_REPORT_FILE,
    FIX_CAUSES,
    PLAN_REVIEW_REPORT_FILE,
    REPORT_WRITE_CMD,
    report_input_path,
)
from pipeline.configuration.status_marks import STATUS_FENCE
from pipeline.configuration.verdicts import FIXER, PLAN_REVIEWER, REPORT_TOOL_ROLES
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

    def test_a_role_that_replies_with_its_report_may_write_none(self):
        for role in ("sec-auditor", "examiner", "tester", "merger"):
            with self.subTest(role=role):
                code, err = self._run(_input("x", verdict="DONE"), **self._session(role))
                self.assertEqual((code, self.own.exists()), (1, False))
                self.assertIn("as your reply", err)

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

    def test_every_role_told_to_use_the_tool_already_has_the_write_tool(self):
        for role in (*REPORT_TOOL_ROLES, FIXER, PLAN_REVIEWER):
            with self.subTest(role=role):
                head = Path(AGENTS_DIR, f"{role}.md").read_text(encoding="utf-8").split("---")[1]
                tools = next(line for line in head.splitlines() if line.startswith("tools:"))
                self.assertIn("Write", tools.removeprefix("tools:").replace(" ", "").split(","))


if __name__ == "__main__":
    unittest.main()
