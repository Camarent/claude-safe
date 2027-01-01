"""The nits store: the nit and inherited findings of one review report, one JSON file per report in the feature's nits folder."""

import contextlib
import io
import json
import os
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_intake, cli_feature, cli_orch, nits_store, steps_review
from pipeline.audit_batch import ARCH_AGENT, SEC_AGENT
from pipeline.backlog_file import BacklogError, BacklogStore
from pipeline.configuration import (
    BACKLOG_NIT_FIX_RE,
    BLOCKED,
    CLEAN,
    DONE,
    ESCALATE,
    EV_DISPATCH,
    EV_REPORT,
    FIXES,
    MODEL_HAIKU,
    NITS_DIR,
    ORCH_LOG,
    PHASES_DIR,
    WORK_DIR,
)
from pipeline.configuration.status_marks import ANSWER_DROP, ANSWER_FIX, NITS_MISSING_KEY
from pipeline.configuration.verdicts import FAIL, PASS
from pipeline.util import work_path
from repo_layout import pipeline_src
from tests.support.tmpdirs import tracked_mkdtemp


def _finding(severity, text, area=None):
    item = {"severity": severity, "file": "a.py", "line": 3, "text": text}
    if area:
        item["area"] = area
    return item


class NitsStoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name

    def _folder(self, feature):
        return os.path.join(self.root, WORK_DIR, feature, NITS_DIR)

    def test_write_keeps_nit_and_inherited_items_with_area(self):
        findings = [
            _finding("nit", "rename x", area="security"),
            _finding("wrong", "bug"),
            _finding("inherited", "old debt"),
        ]
        path = nits_store.write_nits(self.root, "feat", "a1", findings)
        self.assertEqual(path, os.path.join(self._folder("feat"), "feat-a1.json"))
        assert path is not None  # narrows the str | None return for mypy
        with open(path, encoding="utf-8") as f:
            items = json.load(f)
        self.assertEqual([i["text"] for i in items], ["rename x", "old debt"])
        self.assertEqual(items[0]["area"], "security")

    def test_stage_with_phase_uses_feature_folder_and_phase_name(self):
        path = nits_store.write_nits(self.root, "feat/phases/01-x", "a1", [_finding("nit", "n")])
        self.assertEqual(path, os.path.join(self._folder("feat"), "01-x-a1.json"))

    def test_plain_stage_is_its_own_feature(self):
        path = nits_store.write_nits(self.root, "solo", "a1", [_finding("nit", "n")])
        self.assertEqual(path, os.path.join(self._folder("solo"), "solo-a1.json"))

    def test_two_reports_and_same_id_in_two_phases_lose_no_item(self):
        nits_store.write_nits(self.root, "feat/phases/01-x", "a1", [_finding("nit", "one")])
        nits_store.write_nits(self.root, "feat/phases/02-y", "a1", [_finding("nit", "two")])
        nits_store.write_nits(self.root, "feat/phases/01-x", "a2", [_finding("nit", "three")])
        found = nits_store.read_nits(self.root, "feat")
        self.assertEqual(sorted(item["text"] for _, item in found), ["one", "three", "two"])

    def test_rewriting_same_report_overwrites_its_file(self):
        nits_store.write_nits(self.root, "feat", "a1", [_finding("nit", "old")])
        path = nits_store.write_nits(self.root, "feat", "a1", [_finding("nit", "new")])
        assert path is not None  # narrows the str | None return for mypy
        with open(path, encoding="utf-8") as f:
            self.assertEqual([i["text"] for i in json.load(f)], ["new"])
        self.assertEqual(len(os.listdir(self._folder("feat"))), 1)

    def test_read_returns_items_with_stable_ids(self):
        nits_store.write_nits(self.root, "feat", "a1", [_finding("nit", "p"), _finding("inherited", "q")])
        nits_store.write_nits(self.root, "feat", "a2", [_finding("nit", "r")])
        found = nits_store.read_nits(self.root, "feat")
        self.assertEqual(
            [(item_id, item["text"]) for item_id, item in found],
            [("feat-a1#0", "p"), ("feat-a1#1", "q"), ("feat-a2#0", "r")],
        )

    def test_corrupt_file_raises_error_naming_it(self):
        nits_store.write_nits(self.root, "feat", "a1", [_finding("nit", "p")])
        bad = os.path.join(self._folder("feat"), "feat-a9.json")
        with open(bad, "w", encoding="utf-8") as f:
            f.write("{not json")
        with self.assertRaises(nits_store.NitsError) as ctx:
            nits_store.read_nits(self.root, "feat")
        self.assertIn("feat-a9.json", str(ctx.exception))

    def test_non_utf8_file_raises_error_naming_it(self):
        folder = self._folder("feat")
        os.makedirs(folder)
        bad = os.path.join(folder, "feat-a9.json")
        with open(bad, "wb") as f:
            f.write(b"\xff\xfe\x00junk")
        with self.assertRaises(nits_store.NitsError) as ctx:
            nits_store.read_nits(self.root, "feat")
        self.assertIn("feat-a9.json", str(ctx.exception))

    def test_confirmation_text_is_not_filed_as_nit(self):
        findings = [_finding("nit", t) for t in ("DONE", "C3: DONE.", "PASS", "C1: MET", "OK")]
        self.assertIsNone(nits_store.write_nits(self.root, "feat", "a1", findings))
        self.assertEqual(nits_store.read_nits(self.root, "feat"), [])

    def test_no_defect_text_is_not_filed_as_nit(self):
        findings = [_finding("inherited", t) for t in ("no defect", "No defects found.", "no issues", "no findings found")]
        self.assertIsNone(nits_store.write_nits(self.root, "feat", "a1", findings))
        self.assertEqual(nits_store.read_nits(self.root, "feat"), [])

    def test_decoys_that_only_start_like_confirmations_are_kept(self):
        texts = [
            "Requirements text has no test",
            "OK path never closes the file",
            "DONE reports are dropped by the parser",
            "no issue number in the message",
            "DONE -- but the cache is never cleared",
            "PASSED through the old path",
        ]
        path = nits_store.write_nits(self.root, "feat", "a1", [_finding("nit", t) for t in texts])
        assert path is not None  # narrows the str | None return for mypy
        self.assertEqual([item["text"] for _, item in nits_store.read_nits(self.root, "feat")], texts)

    def test_report_without_nit_or_inherited_item_writes_no_file(self):
        path = nits_store.write_nits(self.root, "feat", "a1", [_finding("wrong", "bug")])
        self.assertIsNone(path)
        self.assertFalse(os.path.exists(self._folder("feat")))

    def test_rewrite_without_nit_or_inherited_item_removes_earlier_file(self):
        nits_store.write_nits(self.root, "feat", "a1", [_finding("nit", "old")])
        path = nits_store.write_nits(self.root, "feat", "a1", [_finding("wrong", "bug")])
        self.assertIsNone(path)
        self.assertEqual(nits_store.read_nits(self.root, "feat"), [])

    def test_failed_replace_leaves_old_file_and_no_temp_file(self):
        nits_store.write_nits(self.root, "feat", "a1", [_finding("nit", "old")])
        with mock.patch("pipeline.util.os.replace", autospec=True, side_effect=OSError("boom")), self.assertRaises(OSError):
            nits_store.write_nits(self.root, "feat", "a1", [_finding("nit", "new")])
        found = nits_store.read_nits(self.root, "feat")
        self.assertEqual([item["text"] for _, item in found], ["old"])
        self.assertEqual(os.listdir(self._folder("feat")), ["feat-a1.json"])

    def test_folder_name_is_configuration_constant(self):
        self.assertEqual(NITS_DIR, "nits")


STAGE = "s"
TASK = "t1"
NIT_FINDING = {"severity": "nit", "file": "a.py", "line": 3, "text": "rename x"}


def _report_text(verdict, findings):
    counts = {"wrong": 0, "risky": 0, "nit": len(findings)}
    block = {"verdict": verdict, "counts": counts, "findings": findings}
    return f"VERDICT: {verdict}\nwrong 0, risky 0, nit {len(findings)}\n```json status\n{json.dumps(block)}\n```\nREPORT r1\n"


class ReviewReportNitsFlow(unittest.TestCase):
    """The real orch flow: cli_orch.cmd_report reads a reviewer report file and stores its nit items as one nits file."""

    def setUp(self):
        self.dir = tracked_mkdtemp()
        self.log = Path(self.dir, WORK_DIR, STAGE, ORCH_LOG)
        self.log.parent.mkdir(parents=True)
        for rid in ("r1", "r2"):
            self._dispatch(rid)

    def _dispatch(self, rid):
        event = {"ev": EV_DISPATCH, "id": rid, "task": TASK, "role": "reviewer", "agent": "reviewer", "model": MODEL_HAIKU}
        with open(self.log, "a", encoding="utf-8") as f:
            f.write(json.dumps(event) + "\n")

    def _report(self, rid, text):
        """Runs cmd_report on TEXT; -> the report events of the log."""
        args = types.SimpleNamespace(dir=self.dir, stage=STAGE, id=rid, text=text, replace=False, override=False)
        with contextlib.redirect_stdout(io.StringIO()):
            cli_orch.cmd_report(args)
        events = [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]
        return [e for e in events if e["ev"] == EV_REPORT]

    def test_fail_report_with_nit_writes_one_nits_file(self):
        self._report("r1", _report_text(FAIL, [NIT_FINDING]))
        found = nits_store.read_nits(self.dir, STAGE)
        self.assertEqual([item["text"] for _, item in found], ["rename x"])
        self.assertEqual(os.listdir(nits_store.nits_folder(self.dir, STAGE)), ["s-r1.json"])

    def test_pass_report_with_nit_writes_its_nits_file(self):
        events = self._report("r1", _report_text(PASS, [NIT_FINDING]))
        self.assertEqual(events[-1]["verdict"], PASS)
        self.assertEqual([item["text"] for _, item in nits_store.read_nits(self.dir, STAGE)], ["rename x"])

    def test_store_write_error_is_logged_with_path_and_asks_main(self):
        folder = nits_store.nits_folder(self.dir, STAGE)
        Path(folder).write_text("not a folder", encoding="utf-8")  # a file where the nits folder must be: the write fails
        with self.assertLogs("pipeline.nits_store", level="ERROR") as logs:
            events = self._report("r1", _report_text(FAIL, [NIT_FINDING]))
        self.assertIn("r1", logs.output[0])
        self.assertIn(folder, logs.output[0])
        last = events[-1]
        self.assertIn(folder, last[nits_store.NITS_ERROR_KEY])
        ask = steps_review.nits_ask(types.SimpleNamespace(dir=self.dir, stage=STAGE), {"id": TASK}, last)
        assert ask is not None  # narrows the dict | None return for mypy
        self.assertEqual(ask["action"], "ask_main")
        self.assertIn("r1", ask["message"])


class FileFeatureNitsTest(unittest.TestCase):
    """C1-C4: a feature that finishes with no audit step files each leftover nits item as an open `nit` backlog entry, src the report id."""

    def setUp(self):
        self.dir = tracked_mkdtemp()
        self.store = BacklogStore(Path(self.dir, ".notes", "backlog.md"), "claude-safe", None)

    def _a(self):
        return types.SimpleNamespace(dir=self.dir, feature="feat")

    def _phase_log(self, task="task-a1"):
        log = Path(self.dir, WORK_DIR, "feat", PHASES_DIR, "01-x", ORCH_LOG)
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ev": EV_DISPATCH, "id": "d1", "task": task, "role": "dev", "agent": "dev"}) + "\n")

    def test_c1_finish_without_audit_files_each_leftover_item_with_report_id_src(self):
        nits_store.write_nits(
            self.dir, "feat/phases/01-x", "r1", [_finding("nit", "rename x. Fix: rename x is done"), _finding("inherited", "old debt. Fix: old debt is done")]
        )
        nits_store.write_nits(self.dir, "feat/phases/01-x", "r2", [_finding("nit", "drop y. Fix: drop y is done")])
        self._phase_log()  # no audit step ran
        done = [{"dir": "01-x", "status": "done"}]
        with (
            mock.patch.object(cli_feature, "backlog_store", return_value=self.store),
            mock.patch.object(cli_feature.pf, "read_phases", return_value=done),
            mock.patch.object(cli_feature.pf, "next_open_phase", return_value=None),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(cli_feature._pick_phase(self._a(), None), (None, 0))
        entries = self.store.entries()
        self.assertEqual(
            [(e.kind, e.problem, e.done, e.src) for e in entries],
            [
                ("nit", "a.py: rename x.", "a.py: rename x is done", ("r1",)),
                ("nit", "a.py: old debt.", "a.py: old debt is done", ("r1",)),
                ("nit", "a.py: drop y.", "a.py: drop y is done", ("r2",)),
            ],
        )

    def _run_single_stage(self, rc):
        """Runs cli_feature._feature on a single-stage plan whose stage run ends with RC."""
        a = types.SimpleNamespace(dir=self.dir, feature="feat", dry_run=False)
        passing = {"dirty_block": "", "red_base_block": "", "ensure_work_branch": "", "_single_stage": True}
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch("search.strata.preflight"))
            for name, value in passing.items():
                stack.enter_context(mock.patch.object(cli_feature, name, return_value=value))
            stack.enter_context(mock.patch.object(cli_feature.pr_ops, "sweep_before_branch"))
            stack.enter_context(mock.patch.object(cli_feature.pf, "ensure_finish", return_value=False))
            stack.enter_context(mock.patch.object(cli_feature.Run, "of"))
            stack.enter_context(mock.patch.object(cli_feature.cli_wave, "cmd_run", return_value=rc))
            stack.enter_context(mock.patch.object(cli_feature, "backlog_store", return_value=self.store))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            return cli_feature._feature(a)

    def test_c1_single_stage_plan_files_only_after_a_finished_run(self):
        nits_store.write_nits(self.dir, "feat", "r1", [_finding("nit", "rename x. Fix: rename x is done")])
        self.assertEqual(self._run_single_stage(3), 3)
        self.assertEqual(self.store.entries(), [])
        self.assertEqual(self._run_single_stage(0), 0)
        self.assertEqual([e.problem for e in self.store.entries()], ["a.py: rename x."])

    def test_c2_a_second_finish_adds_no_second_entry(self):
        nits_store.write_nits(self.dir, "feat", "r1", [_finding("nit", "rename x. Fix: rename x is done")])
        filed1 = nits_store.file_feature_nits(self.dir, "feat", self.store)
        filed2 = nits_store.file_feature_nits(self.dir, "feat", self.store)
        self.assertEqual(filed1, (["a.py: rename x."], []))
        self.assertEqual(filed2, (["a.py: rename x."], []))
        entries = self.store.entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].src, ("r1",))

    def test_c3_a_nit_written_after_the_last_audit_is_filed_and_a_settled_one_is_not(self):
        findings = [_finding("nit", f"{text}. Fix: it is done") for text in ("dropped", "planned", "answered fix in a re-audit")]
        nits_store.write_nits(self.dir, "feat/phases/01-x", "r1", findings)
        self._phase_log(task="audit-arch")  # an audit step ran
        for index, row in enumerate(({"answer": ANSWER_DROP}, {"answer": ANSWER_FIX, "planned": "feat/phases/01-x"}, {"answer": ANSWER_FIX})):
            audit_intake.record_answers(self.dir, "feat", {f"01-x-r1#{index}": {**row, "reason": "r", "audit": "audit-arch"}})
        nits_store.write_nits(
            self.dir, "feat/phases/01-x", "r9", [_finding("nit", "found in the review of a fix task. Fix: found in the review of a fix task is done")]
        )
        with mock.patch.object(cli_feature, "backlog_store", return_value=self.store), contextlib.redirect_stdout(io.StringIO()) as out:
            cli_feature._file_leftover_nits(self._a())
        self.assertEqual([e.problem for e in self.store.entries()], ["a.py: answered fix in a re-audit.", "a.py: found in the review of a fix task."])
        self.assertIn("filed 2 leftover nit(s)", out.getvalue())

    def test_c3_an_unreadable_answered_record_files_every_nit(self):
        nits_store.write_nits(self.dir, "feat", "r1", [_finding("nit", "rename x. Fix: rename x is done")])
        Path(audit_intake.answered_path(self.dir, "feat")).write_text("{", encoding="utf-8")
        with (
            mock.patch.object(cli_feature, "backlog_store", return_value=self.store),
            contextlib.redirect_stdout(io.StringIO()),
            self.assertLogs("pipeline.audit_intake", level="WARNING"),
        ):
            cli_feature._file_leftover_nits(self._a())
        self.assertEqual([e.problem for e in self.store.entries()], ["a.py: rename x."])

    def test_c4_a_store_error_is_logged_and_the_finish_goes_on(self):
        nits_store.write_nits(self.dir, "feat", "r1", [_finding("nit", "rename x. Fix: rename x is done")])
        with (
            mock.patch.object(self.store, "add_or_extend", side_effect=BacklogError("the entry reports finished work")),
            self.assertLogs("pipeline.nits_store", level="WARNING") as logs,
        ):
            filed = nits_store.file_feature_nits(self.dir, "feat", self.store)
        self.assertEqual(filed, ([], []))
        self.assertIn("r1", logs.output[0])
        self.assertEqual([item["text"] for _, item in nits_store.read_nits(self.dir, "feat")], ["rename x. Fix: rename x is done"])

    def test_a_nit_with_no_file_or_no_wanted_result_is_named_and_not_filed(self):
        no_file = {**_finding("nit", "stale name. Fix: rename it"), "file": ""}
        findings = [_finding("nit", "job total is 4 s off"), no_file, _finding("nit", "stale name. Fix:"), _finding("nit", "FIX: the helper is gone")]
        nits_store.write_nits(self.dir, "feat", "r1", findings)
        with mock.patch.object(cli_feature, "backlog_store", return_value=self.store), contextlib.redirect_stdout(io.StringIO()) as out:
            cli_feature._file_leftover_nits(self._a())
        self.assertEqual([(e.problem, e.done) for e in self.store.entries()], [("a.py: FIX: the helper is gone", "a.py: the helper is gone")])
        self.assertIn("3 leftover nit(s) not filed", out.getvalue())
        self.assertIn("feat-r1#0, feat-r1#1, feat-r1#2", out.getvalue())

    def test_the_reviewer_is_asked_for_the_wanted_result(self):
        text = Path(pipeline_src(__file__), "agents", "reviewer.md").read_text(encoding="utf-8")
        example = re.search(r"`(Fix: [^`]+)`", text)
        assert example is not None  # narrows the match for mypy
        self.assertRegex(example[1], BACKLOG_NIT_FIX_RE)


class AuditIntakeTest(unittest.TestCase):
    STAGE = "feat"
    REPORT = "audit-arch.md"

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = t.name
        self.stage_dir = os.path.join(self.root, WORK_DIR, self.STAGE)
        os.makedirs(self.stage_dir)
        nits_store.write_nits(self.root, self.STAGE, "r1", [_finding("nit", "rename x"), _finding("nit", "escape the path", area="security")])
        self.open = [item_id for item_id, _ in audit_intake._open_items(self.root, self.STAGE)]
        audit_intake.write_offered(self.stage_dir, self.REPORT, audit_intake._open_items(self.root, self.STAGE))

    def _body(self, rows, verdict=CLEAN):
        return f"VERDICT: {verdict}\n```json status\n" + json.dumps({"verdict": verdict, "nits_answers": rows}) + "\n```\n"

    def _intake(self, body, evs=(), verdict=CLEAN):
        return audit_intake.intake(self.root, self.STAGE, self.stage_dir, "audit-arch", self.REPORT, body, (verdict, ""), list(evs))

    def test_security_item_goes_to_audit_sec_when_sec_runs(self):
        self.assertEqual(audit_intake.route_agent({"area": "security"}, True), SEC_AGENT)

    def test_security_item_goes_to_arch_when_no_audit_sec_runs(self):
        """Also the combined small-batch audit: it runs no audit-sec, and its arch audit carries the security checklist."""
        self.assertEqual(audit_intake.route_agent({"area": "security"}, False), ARCH_AGENT)

    def test_other_items_go_to_audit_arch(self):
        self.assertEqual(audit_intake.route_agent({"area": "style"}, True), ARCH_AGENT)
        self.assertEqual(audit_intake.route_agent({}, True), ARCH_AGENT)

    def test_offer_clause_names_every_open_item(self):
        clause = audit_intake.offer_clause(audit_intake._open_items(self.root, self.STAGE))
        for needle in (self.open[0], "rename x", "a.py:3", self.open[1], "escape the path"):
            self.assertIn(needle, clause)

    def test_missing_answer_gives_the_free_rerun_marker(self):
        verdict, _reason, fields = self._intake(self._body([{"id": self.open[0], "answer": ANSWER_DROP, "reason": "cosmetic"}]))
        self.assertEqual((verdict, fields), (CLEAN, {NITS_MISSING_KEY: [self.open[1]]}))

    def test_answer_without_reason_counts_as_missing(self):
        rows = [{"id": self.open[0], "answer": ANSWER_DROP, "reason": "cosmetic"}, {"id": self.open[1], "answer": ANSWER_FIX, "reason": " "}]
        _verdict, _reason, fields = self._intake(self._body(rows))
        self.assertEqual(fields, {NITS_MISSING_KEY: [self.open[1]]})

    def test_answers_in_the_file_of_an_earlier_run_do_not_count(self):
        rows = [{"id": item_id, "answer": ANSWER_DROP, "reason": "cosmetic"} for item_id in self.open]
        report = Path(work_path(self.stage_dir, self.REPORT, create=True))
        report.write_text(self._body(rows), encoding="utf-8")
        retried = audit_intake.retry_event("audit-arch", self.open)
        verdict, _reason, _fields = self._intake("VERDICT: CLEAN\n", evs=[retried])
        self.assertEqual(verdict, BLOCKED)

    def test_second_gap_after_the_rerun_is_blocked(self):
        retried = audit_intake.retry_event("audit-arch", [self.open[1]])
        verdict, reason, _fields = self._intake(self._body([]), evs=[retried])
        self.assertEqual(verdict, BLOCKED)
        self.assertIn(self.open[1], reason)

    def test_escalated_report_gap_after_the_rerun_is_blocked(self):
        retried = audit_intake.retry_event("audit-arch", [self.open[1]])
        verdict, reason, _fields = audit_intake.intake(
            self.root, self.STAGE, self.stage_dir, "audit-arch-opus", self.REPORT, self._body([]), (CLEAN, ""), [retried]
        )
        self.assertEqual(verdict, BLOCKED)
        self.assertIn(self.open[1], reason)

    def test_fix_answer_makes_the_clean_audit_fixes_and_names_the_id(self):
        rows = [{"id": self.open[0], "answer": ANSWER_DROP, "reason": "cosmetic"}, {"id": self.open[1], "answer": ANSWER_FIX, "reason": "real escape"}]
        verdict, reason, fields = self._intake(self._body(rows))
        self.assertEqual((verdict, fields), (FIXES, {}))
        self.assertIn(self.open[1], reason)

    def test_a_fix_answer_in_a_re_audit_opens_no_new_round(self):
        rows = [{"id": item_id, "answer": ANSWER_FIX, "reason": "small"} for item_id in self.open]
        for step in ("audit-arch-2", "audit-arch-3-opus"):
            with self.subTest(step):
                verdict, _reason, _fields = audit_intake.intake(self.root, self.STAGE, self.stage_dir, step, self.REPORT, self._body(rows), (CLEAN, ""), [])
                self.assertEqual(verdict, CLEAN)

    def _fix_first(self, step, verdict, second_row=None):
        """The first report of STEP answers fix for the first item; SECOND_ROW is its answer for the second one."""
        rows = [{"id": self.open[0], "answer": ANSWER_FIX, "reason": "real"}, *([second_row] if second_row else [])]
        return audit_intake.intake(self.root, self.STAGE, self.stage_dir, step, self.REPORT, self._body(rows, verdict), (verdict, ""), [])

    def _next_pass(self, step, evs=()):
        """The next pass of the audit is offered only the open items, drops them, and overwrites the report."""
        still_open = audit_intake._open_items(self.root, self.STAGE)
        audit_intake.write_offered(self.stage_dir, self.REPORT, still_open)
        rows = [{"id": item_id, "answer": ANSWER_DROP, "reason": "cosmetic"} for item_id, _ in still_open]
        return audit_intake.intake(self.root, self.STAGE, self.stage_dir, step, self.REPORT, self._body(rows), (CLEAN, ""), list(evs))

    def _report_fix_plan(self, step="fix-plan-1", verdict=DONE):
        asked = [{"ev": "report", "task": "audit-arch", "verdict": FIXES}]
        audit_intake.intake_report(self.root, self.STAGE, self.stage_dir, {"role": "architect", "task": step}, "", verdict, "", asked)

    def _assert_planned(self, verdict, reason):
        self.assertEqual(verdict, FIXES)
        self.assertIn(self.open[0], reason)
        clause = audit_intake.fix_nits_clause(self.root, self.STAGE, ["audit-arch"])
        self.assertIn("rename x", clause)
        self.assertNotIn("escape the path", clause)
        self.assertEqual(audit_intake.settled_nits(self.root, self.STAGE), {self.open[1]})  # no fix plan reported yet
        self._report_fix_plan()
        self.assertIn("rename x", audit_intake.fix_nits_clause(self.root, self.STAGE, ["audit-arch"]))
        self.assertEqual(audit_intake.settled_nits(self.root, self.STAGE), set(self.open))

    def test_a_fix_answer_reaches_the_fix_plan_after_the_free_re_run(self):
        self._fix_first("audit-arch", CLEAN)  # the second item has no answer: the audit runs again
        verdict, reason, _fields = self._next_pass("audit-arch", [audit_intake.retry_event("audit-arch", [self.open[1]])])
        self._assert_planned(verdict, reason)

    def test_a_fix_answer_reaches_the_fix_plan_after_the_opus_rerun(self):
        drop = {"id": self.open[1], "answer": ANSWER_DROP, "reason": "cosmetic"}
        self.assertEqual(self._fix_first("audit-arch", ESCALATE, drop)[0], ESCALATE)  # every item is answered: the rerun is offered none
        verdict, reason, _fields = self._next_pass("audit-arch-opus")
        self._assert_planned(verdict, reason)

    def test_a_fix_answer_is_planned_once_and_only_by_its_own_audit(self):
        drop = {"id": self.open[1], "answer": ANSWER_DROP, "reason": "cosmetic"}
        self._fix_first("audit-arch", ESCALATE, drop)
        self.assertEqual(self._next_pass("audit-sec")[0], CLEAN)
        self.assertEqual(self._next_pass("audit-arch-opus")[0], FIXES)
        self._report_fix_plan()
        self.assertEqual(self._next_pass("audit-arch")[0], CLEAN)

    def test_a_stale_re_run_of_the_audit_before_the_fix_plan_keeps_the_fix_answer(self):
        drop = {"id": self.open[1], "answer": ANSWER_DROP, "reason": "cosmetic"}
        self.assertEqual(self._fix_first("audit-arch", CLEAN, drop)[0], FIXES)
        verdict, reason, _fields = self._next_pass("audit-arch")  # the stage head moved: the audit runs again and finds nothing more
        self._assert_planned(verdict, reason)

    def test_only_a_finished_first_fix_plan_takes_the_fix_answers(self):
        drop = {"id": self.open[1], "answer": ANSWER_DROP, "reason": "cosmetic"}
        self._fix_first("audit-arch", CLEAN, drop)
        self._report_fix_plan(verdict=BLOCKED)
        self._report_fix_plan("fix-plan-2")
        self.assertEqual(audit_intake.settled_nits(self.root, self.STAGE), {self.open[1]})

    def test_a_fix_answer_of_a_re_audit_stays_open_for_the_finish(self):
        drop = {"id": self.open[1], "answer": ANSWER_DROP, "reason": "cosmetic"}
        self.assertEqual(self._fix_first("audit-arch-2", CLEAN, drop)[0], CLEAN)
        self.assertEqual(audit_intake.settled_nits(self.root, self.STAGE), {self.open[1]})

    def _report(self, findings, role="arch-auditor", task="audit-arch-3"):
        """-> the verdict cmd_report keeps for a FIXES audit report whose status block lists FINDINGS (None: no list, two nits counted)."""
        block = {"verdict": FIXES, "counts": {"wrong": 0, "risky": 0, "nit": 2}}
        if findings is not None:
            block["findings"] = [{"severity": s, "file": "a.py", "line": 1, "text": "x"} for s in findings]
        body = f"VERDICT: FIXES\n0 blocker, 0 should-fix, 2 nit.\n\n```json status\n{json.dumps(block)}\n```\n"
        return audit_intake.intake_report(self.root, self.STAGE, self.stage_dir, {"role": role, "task": task}, body, FIXES, "", [])[0]

    def test_an_audit_with_only_nits_is_clean_so_the_driver_asks_nothing(self):
        for task in ("audit-arch", "audit-arch-3"):
            with self.subTest(task):
                self.assertEqual(self._report(["nit", "nit"], task=task), CLEAN)

    def test_a_defect_an_unlisted_count_or_a_ux_report_keeps_fixes(self):
        self.assertEqual(self._report(["nit", "risky"]), FIXES)
        self.assertEqual(self._report(["wrong"]), FIXES)
        self.assertEqual(self._report(None), FIXES)
        self.assertEqual(self._report([]), FIXES)
        self.assertEqual(self._report(["nit"], role="ux-reviewer", task="audit-ux"), FIXES)

    def test_all_drop_answers_keep_the_audit_clean(self):
        rows = [{"id": item_id, "answer": ANSWER_DROP, "reason": "not worth it"} for item_id in self.open]
        self.assertEqual(self._intake(self._body(rows))[0], CLEAN)

    def test_answered_ids_are_recorded_and_not_offered_again(self):
        rows = [{"id": self.open[0], "answer": ANSWER_DROP, "reason": "cosmetic"}]
        self._intake(self._body(rows))
        self.assertEqual([item_id for item_id, _ in audit_intake._open_items(self.root, self.STAGE)], [self.open[1]])

    def test_unanswered_ids_stay_open_and_nits_files_keep_every_item(self):
        self._intake(self._body([]))
        self.assertEqual(len(audit_intake._open_items(self.root, self.STAGE)), 2)
        self.assertEqual(len(nits_store.read_nits(self.root, self.STAGE)), 2)

    def test_second_intake_of_the_same_report_changes_nothing(self):
        rows = [{"id": item_id, "answer": ANSWER_DROP, "reason": "not worth it"} for item_id in self.open]
        self._intake(self._body(rows))
        path = audit_intake.answered_path(self.root, self.STAGE)
        before = Path(path).read_text(encoding="utf-8")
        self.assertFalse(audit_intake.record_answers(self.root, self.STAGE, {self.open[0]: {"answer": ANSWER_DROP, "reason": "not worth it"}}))
        self._intake(self._body(rows))
        self.assertEqual(Path(path).read_text(encoding="utf-8"), before)
        self.assertEqual(audit_intake._open_items(self.root, self.STAGE), [])


if __name__ == "__main__":
    unittest.main()
