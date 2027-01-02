"""Whose work an open ask is (ask_cause): which asks start a fixer session of the pause hook at once."""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import blocked_notice, fixer_hook
from pipeline.ask_cause import cause_of
from pipeline.configuration import (
    BLOCKED_FILE,
    EV_RETRY,
    EVENT_CAUSES,
    EXIT_BLOCKED,
    EXIT_OK,
    FIX_FIXED,
    FIXER_FALLBACK_ASK,
    NO_REPORT_REASON,
    ORCH_LOG,
)
from pipeline.configuration.ask_causes import ASK_CODE, ASK_DECISION, ASK_PIPELINE, CODE_SCRIPT_CAUSES
from pipeline.configuration.blocked_notice import BLOCKED_NOTICE_TOOLING
from pipeline.configuration.pr_gates import ALERTS_MARK, CHECKS_RED_MARK, CI_RED_PREFIX, PR_GATES_RED_MARK
from pipeline.configuration.step_texts import SCRIPT_CRASH_REASON
from pipeline.fixer_hook import FixerSettings, record_to_stage, report_path
from pipeline.last_resort import lead_lines
from pipeline.plan_files import task_digests

ON = FixerSettings(enabled=True, max_runs=2)


class AskCauseCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def rows(self, ask, *reports):
        """-> the events of ASK: a dispatch and a report for each (role, verdict, report text, dispatch cause)."""
        evs = []
        for n, (role, verdict, text, cause) in enumerate(reports):
            path = self.folder / f"report-{ask}-{n}.md"
            path.write_text(f"VERDICT: {verdict}\n{text}\n", encoding="utf-8")
            rid = f"{ask}-{n}"
            evs.append({"ev": "dispatch", "id": rid, "task": ask, "role": role, "model": None, "cause": cause, "t": n})
            evs.append({"ev": "report", "id": rid, "task": ask, "role": role, "verdict": verdict, "file": str(path), "reason": "report line", "t": n})
        return evs

    def log(self, evs):
        (self.folder / ORCH_LOG).write_text("".join(json.dumps(e) + "\n" for e in evs), encoding="utf-8")


class ClassTest(AskCauseCase):
    def kind(self, ask, *reports):
        return cause_of(self.rows(ask, *reports), ask).kind

    def test_findings_and_failed_reviews_are_project_code(self):
        for ask, role, verdict in (
            ("audit-exam-L7-2", "examiner", "FIXES"),
            ("audit-sec-2", "sec-auditor", "FIXES"),
            ("task-1", "reviewer", "FAIL"),
            ("task-1", "reviewer", "ESCALATE"),
            ("final-webtest", "web-tester", "FAIL"),
            ("final-test", "tester", "FAIL"),
            ("merge-fix-b1", "merger", "FAIL"),
        ):
            with self.subTest(role=role, verdict=verdict):
                self.assertEqual(self.kind(ask, (role, verdict, "", "other")), ASK_CODE)

    def test_a_script_speaks_about_the_code_only_when_it_runs_its_checks(self):
        for cause in EVENT_CAUSES:
            with self.subTest(cause=cause):
                want = ASK_CODE if cause in CODE_SCRIPT_CAUSES else ASK_PIPELINE
                self.assertEqual(self.kind("task-1", ("script", "FAIL", "", cause)), want)
                self.assertEqual(self.kind("task-1", ("script", "BLOCKED", "the tool is missing", cause)), ASK_PIPELINE)
        for step, want in (
            ("final-test-2", ASK_CODE),
            ("test-lines-2", ASK_CODE),
            ("acceptance", ASK_CODE),
            ("merge-b1", ASK_CODE),
            ("fix-gate-b1", ASK_CODE),
            ("cleanup", ASK_PIPELINE),
        ):
            with self.subTest(step=step):
                self.assertEqual(self.kind(step, ("script", "FAIL", "", "other")), want)

    def test_a_red_run_that_misses_a_module_or_crashed_is_a_pipeline_fault(self):
        for cause in ("test_run", "task_gates"):
            self.assertEqual(self.kind("task-1", ("script", "FAIL", "ModuleNotFoundError: No module named 'x'", cause)), ASK_PIPELINE)
        evs = self.rows("task-1", ("script", "FAIL", "", "test_run"))
        evs[-1]["reason"] = SCRIPT_CRASH_REASON
        self.assertEqual(cause_of(evs, "task-1").kind, ASK_PIPELINE)

    def test_a_blocked_pull_request_step_is_judged_by_its_report(self):
        for text, want in (
            (f"{CI_RED_PREFIX}stage/x at abc: unit", ASK_CODE),
            (f"{PR_GATES_RED_MARK}stage/x: `make lint`", ASK_CODE),
            (f"repo: 2{ALERTS_MARK}\nrule high a.py:3", ASK_CODE),
            (f"checks of stage/x at abc{CHECKS_RED_MARK}unit): merge by hand", ASK_CODE),
            ("gh pr merge failed: HTTP 502", ASK_PIPELINE),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.kind("pr-ready", ("script", "BLOCKED", text, "other")), want)

    def test_a_plan_fault_or_nothing_known_stays_with_the_fixer(self):
        for role, verdict, text in (
            ("reviewer", "FAIL", "PLAN-ERROR: task-1.md names a file that is gone"),
            ("dev", "ESCALATE", "ESCALATE: PLAN GAP: missing: a file"),
            ("architect", "BLOCKED", ""),
            ("examiner", "BLOCKED", ""),
            ("merger", "BLOCKED", "NEED: a commit"),
        ):
            with self.subTest(role=role, text=text):
                self.assertEqual(self.kind("task-1", (role, verdict, text, "other")), ASK_PIPELINE)
        self.assertEqual(cause_of([], "task-1"), (ASK_PIPELINE, None))
        self.assertEqual(cause_of([], FIXER_FALLBACK_ASK), (ASK_PIPELINE, None))

    def test_a_spec_that_contradicts_itself_or_no_fix_is_a_decision(self):
        self.assertEqual(self.kind("task-1", ("reviewer", "FAIL", "SPEC-CONFLICT: C1 against the plan", "other")), ASK_DECISION)
        evs = self.rows("task-1", ("dev", "BLOCKED", "", "other"))
        evs[-1]["marks"] = {"no_fix": "the library has the fault"}
        self.assertEqual(cause_of(evs, "task-1").kind, ASK_DECISION)

    def test_a_dev_that_gives_up_on_a_failed_review_or_a_red_test_leaves_project_code(self):
        red = ("script", "FAIL", "", "test_run")
        for before in (("reviewer", "FAIL", "", "other"), red):
            for after in (("dev", "BLOCKED", "", "other"), ("dev", "ESCALATE", "", "other"), ("dev", "DONE", "", "other")):
                with self.subTest(before=before[0], after=after[1]):
                    self.assertEqual(self.kind("task-1", before, after), ASK_CODE)
        green = ("script", "DONE", "", "test_run")
        self.assertEqual(self.kind("task-1", red, ("dev", "DONE", "", "other"), green, ("dev", "BLOCKED", "", "other")), ASK_CODE)
        for given_up in ("BLOCKED", "ESCALATE"):  # no earlier report says why: the next rung of the ladder is asked, not the fixer
            self.assertEqual(self.kind("task-1", ("dev", given_up, "no idea", "other")), ASK_CODE)
        self.assertEqual(self.kind("task-1", ("dev", "ESCALATE", "", "other"), ("dev", "ESCALATE", "", "other")), ASK_CODE)
        self.assertEqual(self.kind("task-1", red, ("dev", "ESCALATE", "ESCALATE: PLAN GAP: missing: no such file", "other")), ASK_PIPELINE)

    def test_a_report_that_says_nothing_is_a_pipeline_fault(self):
        evs = self.rows("task-1", ("reviewer", "FAIL", "", "other"))
        evs[-1]["reason"] = NO_REPORT_REASON
        self.assertEqual(cause_of(evs, "task-1").kind, ASK_PIPELINE)

    def test_a_session_that_never_reported_is_one_too_whatever_an_older_report_says(self):
        evs = self.rows("task-1", ("script", "FAIL", "", "test_run"), ("dev", "DONE", "", "other"))[:-1]
        self.assertEqual(cause_of(evs, "task-1"), (ASK_PIPELINE, None))

    def test_a_retry_starts_the_ask_over(self):
        evs = [*self.rows("task-1", ("reviewer", "FAIL", "", "other")), {"ev": EV_RETRY, "task": "task-1", "t": 9}]
        self.assertEqual(cause_of(evs, "task-1").kind, ASK_PIPELINE)


class FactsTest(AskCauseCase):
    """What the task file and the repo say against the words of a dev or of an output. A project with one package and one task."""

    def setUp(self):
        super().setUp()
        self.root = self.folder
        self.folder = self.root / ".work" / "s"
        self.folder.mkdir(parents=True)
        for name in ("src/myapp/core.py", "pytest.ini"):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).touch()
        for args in (("init", "-q"), ("add", "src", "pytest.ini")):
            subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True)
        self.task("src/other/newmod.py, helper.py")

    def task(self, paths):
        (self.folder / "task-1.md").write_text(f"# task-1: t\nPredicted paths: {paths}\n", encoding="utf-8")

    def red(self, text, folder=None):
        return cause_of(self.rows("task-1", ("script", "FAIL", text, "test_run")), "task-1", str(self.folder) if folder is None else folder).kind

    def test_a_missing_piece_of_the_project_is_work_for_a_dev(self):
        for text in (
            "ModuleNotFoundError: No module named 'myapp.core'",  # in the repo
            "E   ModuleNotFoundError: No module named 'other.newmod'",  # a folder the task makes
            "python3: No module named helper",  # a file the task makes
            "sh: 1: src/tool: command not found",
            "ModuleNotFoundError: No module named 'coverage'\nModuleNotFoundError: No module named 'helper'",
        ):
            with self.subTest(text):
                self.assertEqual(self.red(text), ASK_CODE)
                self.assertEqual(self.red(text, ""), ASK_PIPELINE)

    def test_a_missing_piece_of_the_environment_is_not(self):
        for text in (
            "ModuleNotFoundError: No module named 'coverage'",
            "ModuleNotFoundError: No module named 'pytest'",  # pytest.ini is no such module
            "bash: src/run.sh: line 3: jq: command not found",  # the script is there, the tool is not
            "no config path",
            "FAIL exit 127 (log: x)\nNo module named 'helper'",
        ):
            with self.subTest(text):
                self.assertEqual(self.red(text), ASK_PIPELINE)

    def gap(self, asked=("dev", "ESCALATE", "ESCALATE: PLAN GAP: other: it is wrong", "other"), verdict="DONE", change=False):
        """-> the class after the architect answered ASKED with VERDICT and the next step says the same again; CHANGE: he changed the task file."""
        evs = self.rows("task-1", asked, ("architect", verdict, "", "other"), *([asked] if verdict == "DONE" else []))
        evs[2]["task_files"] = task_digests(str(self.folder))
        if change:
            self.task("src/other/newmod.py")
        return cause_of(evs, "task-1", str(self.folder)).kind

    def test_a_gap_only_the_dev_sees_is_no_fault_of_the_plan(self):
        for verdict in ("DONE", "BLOCKED"):
            with self.subTest(verdict):
                self.assertEqual(self.gap(verdict=verdict), ASK_CODE)

    def test_a_gap_the_architect_confirmed_or_a_reviewer_names_stays_one(self):
        self.assertEqual(self.gap(change=True), ASK_PIPELINE)
        for verdict in ("DONE", "BLOCKED"):
            self.assertEqual(self.gap(("reviewer", "FAIL", "PLAN-ERROR: a wrong path", "other"), verdict), ASK_PIPELINE)
        self.assertEqual(self.gap(("script", "FAIL", "the Test line runs no test", "test_run"), "BLOCKED"), ASK_PIPELINE)  # not a dev's word


class HookTest(AskCauseCase):
    """The pause hook with a real stage log, a stub driver and a stub fixer."""

    def run_hook(self, asks, codes):
        sent = []

        def fixer(stage, runnable, reports, brief=""):
            sent.append(list(runnable))
            for ask in runnable:
                path = Path(report_path(stage, ask))
                path.parent.mkdir(exist_ok=True)
                path.write_text(f"ask id: {ask}\nstep: s\ncause: pipeline\nstatus: {FIX_FIXED}\nproof command: x\n", encoding="utf-8")

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = fixer_hook.supervise(str(self.folder), str(self.folder), lambda: codes.pop(0), fixer, lambda _f: asks, ON, record_to_stage)
        return code, sent, err.getvalue()

    def test_a_proved_finding_starts_no_session_and_names_what_the_lead_does(self):
        self.log(self.rows("audit-exam-L7-2", ("examiner", "FIXES", "", "other")))
        code, sent, err = self.run_hook(["audit-exam-L7-2"], [EXIT_BLOCKED])
        self.assertEqual((code, sent), (EXIT_BLOCKED, []))
        self.assertIn("FIXES of the examiner is project code", err)
        self.assertIn(str(self.folder / "report-audit-exam-L7-2-0.md"), err)

    def test_only_the_pipeline_ask_of_a_mixed_block_gets_a_session(self):
        self.log([*self.rows("task-1", ("reviewer", "FAIL", "", "other")), *self.rows("task-2", ("architect", "BLOCKED", "", "other"))])
        code, sent, _ = self.run_hook(["task-1", "task-2"], [EXIT_BLOCKED, EXIT_OK])
        self.assertEqual((code, sent), (EXIT_OK, [["task-2"]]))

    def test_the_blocked_message_says_what_the_lead_does(self):
        self.log(self.rows("task-1", ("reviewer", "FAIL", "", "other")))
        (self.folder / BLOCKED_FILE).write_text("task-1: review failed\n", encoding="utf-8")
        self.assertIn("FAIL of the reviewer is project code", blocked_notice.blocked_text("p / s", str(self.folder), ""))
        self.log(self.rows("task-1", ("architect", "BLOCKED", "", "other")))
        self.assertTrue(blocked_notice.blocked_text("p / s", str(self.folder), "").endswith(BLOCKED_NOTICE_TOOLING))

    def test_the_line_names_each_ask_that_is_no_pipeline_fault(self):
        self.log([*self.rows("task-1", ("reviewer", "FAIL", "", "other")), *self.rows("task-2", ("architect", "BLOCKED", "", "other"))])
        self.assertEqual(list(lead_lines(self.folder, ["task-2", "task-1", "blocked"])), ["task-1"])


if __name__ == "__main__":
    unittest.main()
