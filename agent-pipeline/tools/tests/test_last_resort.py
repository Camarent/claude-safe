"""The fixer on project code is the last resort: each kind of block needs every escalation of its kind to have taken a turn, and it gets one session."""

import argparse
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import dev_rung, fixer_hook, fixer_metrics, last_resort, steps_red
from pipeline.configuration import (
    AGENT_RETRY_KEY,
    BLOCKED_FILE,
    ENV_AGENTS_DIR,
    ENV_FIXER_CHILD,
    EXIT_BLOCKED,
    EXIT_OK,
    FIX_FIXED,
    FIX_NEEDS_LEAD,
    FIXER_CHILD_ON,
    FIXER_RETRY_NOTE_PREFIX,
    METRICS_LOG,
    NO_REPORT_REASON,
    ORCH_LOG,
    project,
)
from pipeline.configuration.ask_causes import CASE_LAST_RESORT, CASE_PIPELINE, RUNG_MARK
from pipeline.configuration.event_causes import CODE_NO_TURN
from pipeline.fixer_hook import FixerSettings, record_to_stage, report_path
from pipeline.util import append_jsonl, read_jsonl
from tests.orch_harness import start_index_patch, stop_index_patch
from tests.support.entry_stage import LOOK, FixRoundDrive, LookDrive
from tests.support.tmpdirs import tracked_mkdtemp

KEY = "ghp_" + "a1B2" * 9  # the form of a token, made up
ON = FixerSettings(enabled=True, max_runs=3, max_extra_attempts=1)


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


class Block:
    """A stored stage that stopped on project code: its events, task files and session rows."""

    def __init__(self):
        self.folder = Path(tracked_mkdtemp())
        self.evs: list[dict] = []
        self.tasks: list[str] = []

    def sent(self, task, role, model=None, **extra):
        self.evs.append({"ev": "dispatch", "id": f"a{len(self.evs)}", "task": task, "role": role, "model": model, "cause": "other", "t": 1, **extra})
        return self

    def said(self, verdict, role=None, **extra):
        last = next(e for e in reversed(self.evs) if e["ev"] == "dispatch")
        row = {"ev": "report", "id": last["id"], "task": last["task"], "role": role or last["role"], "verdict": verdict, "file": "r.md", "reason": "x", "t": 1}
        self.evs.append({**row, **extra})
        return self

    def ladder(self, task, *models):
        """Each dev run of MODELS on TASK ends in a red test run."""
        for model in models:
            self.sent(task, "dev", model).said("DONE").sent(task, "script", cause="test_run").said("FAIL")
        return self

    def round(self, step, task, look="", finding="E1"):
        """Fix round STEP with one task, which one dev works on."""
        asked = [{"id": finding, "audit": look, "severity": "high", "place": "", "text": "x"}] if look else []
        self.sent(step, "architect", known=["task-1", *self.tasks], findings_asked=asked).said("DONE")
        self.tasks.append(task)
        (self.folder / f"{task}.md").write_text(f"# {task}: t\nAudit-fix: yes\n" + (f"Answers: {look}/{finding}\n" if look else ""), encoding="utf-8")
        return self.sent(task, "dev", "haiku").said("DONE")

    def devs(self):
        return [e["id"] for e in self.evs if e["ev"] == "dispatch" and e["role"] in ("dev", "merger")]

    def write(self, **turns):
        """Write the stage; TURNS: dispatch id -> the turns of its session (default 5), None for no session at all; without a turn it left no report either."""
        silent = {i for i, n in turns.items() if not n}
        evs = [{**e, "reason": NO_REPORT_REASON} if e["ev"] == "report" and e["id"] in silent else e for e in self.evs]
        listed = "".join(f"- {t} a - review: task\n" for t in ("task-1", *self.tasks))
        (self.folder / "TASKS.md").write_text(f"## Tasks\n{listed}", encoding="utf-8")
        (self.folder / ORCH_LOG).write_text("".join(json.dumps(e) + "\n" for e in evs), encoding="utf-8")
        ran = [{"ev": "session", "id": i, "turns": turns.get(i, 5)} for i in ("other", *self.devs()) if turns.get(i, 5) is not None]
        (self.folder / METRICS_LOG).write_text("".join(json.dumps(r) + "\n" for r in ran), encoding="utf-8")
        return self


def open_row(look, finding="E1"):
    return [{"id": finding, "audit": look, "text": "x"}]


def blocks():
    """-> {kind: (the block, its ask, the rungs that exist for it)}"""
    gate = Block()
    for model in ("haiku", "sonnet"):
        gate.sent("fix-gate-b1", "dev", model).said("DONE").sent("merge-b1", "script").said("FAIL")
    return {
        "red test": (Block().ladder("task-1", "haiku", "sonnet"), "task-1", ["haiku", "sonnet"]),
        "red test of an older version with a stronger model": (Block().ladder("task-1", "sonnet", "opus"), "task-1", ["sonnet", "opus"]),
        "review": (Block().ladder("task-1", "haiku", "sonnet").sent("task-1", "reviewer", "haiku").said("FAIL"), "task-1", ["haiku", "sonnet"]),
        "audit": (
            Block()
            .round("fix-plan-1", "task-2", "audit-sec", "S1")
            .round("fix-plan-2", "task-3", "audit-sec", "S2")
            .sent("audit-sec-3", "sec-auditor")
            .said("FIXES"),
            "audit-sec-3",
            ["fix-plan-1", "fix-plan-2"],
        ),
        "examiner": (
            Block()
            .round("fix-plan-1", "task-2", LOOK)
            .round("fix-plan-exam", "task-3", LOOK)
            .sent(f"{LOOK}-3", "examiner")
            .said("FIXES", open_findings=open_row(LOOK)),
            f"{LOOK}-3",
            ["fix-plan-1", "fix-plan-exam"],
        ),
        "final test": (Block().round("fix-plan-test", "task-2").sent("final-test-2", "tester").said("FAIL"), "final-test-2", ["fix-plan-test"]),
        "web test": (Block().round("fix-plan-web", "task-2").sent("final-webtest-b2", "web-tester").said("FAIL"), "final-webtest-b2", ["fix-plan-web"]),
        "test lines": (Block().round("fix-plan-test-lines", "task-2").sent("test-lines-2", "script").said("FAIL"), "test-lines-2", ["fix-plan-test-lines"]),
        "pull request": (
            Block().round("fix-plan-pr-1", "task-2").sent("pr-ready-2", "script", cause="test_run").said("FAIL"),
            "pr-ready-2",
            ["fix-plan-pr-1"],
        ),
        "gate after a merge": (gate, "merge-b1", ["haiku", "sonnet"]),
        "merge conflict": (Block().sent("merge-fix-b1", "merger", "sonnet").said("FAIL"), "merge-fix-b1", ["merger of the conflict"]),
        "rebase of a retried task": (Block().sent("merge-fix-task-3", "merger", "sonnet").said("FAIL"), "merge-fix-task-3", ["merger of the conflict"]),
        "its second rebase": (Block().sent("merge-fix-task-3-2", "merger", "sonnet").said("FAIL"), "merge-fix-task-3-2", ["merger of the conflict"]),
    }


class RungsTest(unittest.TestCase):
    def test_every_kind_gets_the_fixer_only_after_each_of_its_rungs_took_a_turn(self):
        for kind, (block, ask, rungs) in blocks().items():
            with self.subTest(kind):
                case = last_resort.case_of(block.write().folder, ask)
                self.assertEqual((case.case, [r.name for r in case.rungs]), (CASE_LAST_RESORT, rungs), case.line)
                self.assertEqual(len(block.devs()), len(rungs))

    def test_no_kind_gets_it_with_a_rung_that_took_no_turn_or_never_ran(self):
        for kind, (block, ask, rungs) in blocks().items():
            for rid, rung in zip(block.devs(), rungs, strict=True):
                if "merger" in rung or (rung in ("haiku", "sonnet", "opus") and rung != "sonnet") or rungs[-1] == "opus":
                    continue  # a merger without a report is a fault of the pipeline; a lower model is not missed once a higher one ran
                for turns in (0, None):
                    with self.subTest(kind, rung=rung, turns=turns):
                        picked = last_resort.pick(str(block.write(**{rid: turns}).folder), [ask])
                        self.assertEqual(picked.asks, [])
                        self.assertIn(f"no fixer runs: {rung};", picked.reasons[ask])

    def test_a_rung_that_was_never_sent_is_missing_too(self):
        alone = {
            "task-1": Block().ladder("task-1", "haiku"),
            "audit-sec-2": Block().sent("audit-sec-2", "sec-auditor").said("FIXES"),
            f"{LOOK}-2": Block().round("fix-plan-1", "task-2", LOOK).sent(f"{LOOK}-2", "examiner").said("FIXES", open_findings=open_row(LOOK)),
            "final-test": Block().sent("final-test", "tester").said("FAIL"),
            "final-webtest": Block().sent("final-webtest", "web-tester").said("FAIL"),
            "test-lines": Block().sent("test-lines", "script").said("FAIL"),
            "pr-ready": Block().sent("pr-ready", "script", cause="test_run").said("FAIL"),
            "merge-b1": Block().sent("merge-b1", "script").said("FAIL"),
            "some-check": Block().sent("some-check", "tester").said("FAIL"),
        }
        for ask, block in alone.items():
            with self.subTest(ask):
                self.assertEqual(last_resort.case_of(block.write().folder, ask).case, "")

    def test_the_lost_run_of_another_provider_is_no_turn(self):
        block = Block().ladder("task-1", "haiku", "sonnet")
        last = block.devs()[1]
        block.evs = [{**e, "reason": NO_REPORT_REASON} if e["ev"] == "report" and e["id"] == last else e for e in block.evs]
        block.write()
        rows = [{**r, "lost": True} if r["id"] == block.devs()[1] else r for r in read_jsonl(str(block.folder / METRICS_LOG))]
        (block.folder / METRICS_LOG).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        self.assertIn("sonnet", last_resort.case_of(block.folder, "task-1").line)

    def test_a_finding_the_extra_round_was_not_asked_for_has_had_no_extra_round(self):
        block, ask, _ = blocks()["examiner"]
        block.evs[-1]["open_findings"] += open_row(LOOK, "E7")
        self.assertIn("no fixer runs: fix-plan-exam;", last_resort.case_of(block.write().folder, ask).line)

    def test_a_step_without_a_fix_round_goes_there_at_once_and_a_decision_never(self):
        case = last_resort.case_of(Block().sent("acceptance", "script").said("FAIL").write().folder, "acceptance")
        self.assertEqual((case.case, case.rungs), (CASE_LAST_RESORT, ()))
        block = Block().ladder("task-1", "haiku", "sonnet").sent("task-1", "reviewer").said("FAIL", marks={"no_fix": "the library"})
        self.assertIn("a decision", last_resort.case_of(block.write().folder, "task-1").line)

    def test_a_reset_by_the_lead_or_the_fixer_starts_the_ladder_over_and_an_automatic_retry_does_not(self):
        for extra, want in (({"manual": True}, ""), ({"manual": True, "note": "fixer: report"}, ""), ({}, CASE_LAST_RESORT)):
            with self.subTest(extra):
                block = Block().ladder("task-1", "haiku", "sonnet")
                block.evs.append({"ev": "retry", "task": "task-1", "t": 2, **extra})
                block.ladder("task-1", "haiku")
                with mock.patch.object(last_resort, "FIXER_RETRY_NOTE_PREFIX", "fixer:"):
                    self.assertEqual(last_resort.case_of(block.write().folder, "task-1").case, want)

    def test_a_failed_run_of_another_provider_is_shown_but_does_not_stand_for_the_rung(self):
        """Its step runs again on the model of the rung: with a session of that one the rung ran."""
        block = Block().ladder("task-1", "haiku", "sonnet")
        last = block.devs()[1]
        block.write(**{last: None})
        append_jsonl(str(block.folder / METRICS_LOG), {"ev": "session", "id": last, "agent": "dev", "model": "other", "turns": 7, "lost": True})
        evs = read_jsonl(str(block.folder / ORCH_LOG))
        ran = steps_red.rungs_ran(str(block.folder), "task-1", evs)
        self.assertEqual([(r.step, r.failed) for r in ran], [(block.devs()[0], False), (last, True)])
        self.assertTrue(last_resort.case_of(block.folder, "task-1").missing)
        append_jsonl(str(block.folder / METRICS_LOG), {"ev": "session", "id": last, "agent": "dev", "model": "sonnet", "turns": 4})
        self.assertEqual(last_resort.case_of(block.folder, "task-1").case, CASE_LAST_RESORT)

    def test_the_brief_after_a_red_check_is_the_text_of_the_stop_without_its_secrets(self):
        block = Block().ladder("task-1", "haiku", "sonnet").write()
        key = "ghp_" + "a1B2" * 9
        (block.folder / "red-stop-task-1.md").write_text(f"test_x fails: token {key}\n- a0 haiku: r.md\n", encoding="utf-8")
        brief = last_resort.pick(str(block.folder), ["task-1"]).brief()
        self.assertIn("test_x fails", brief)
        self.assertNotIn(key, brief)
        self.assertNotIn("then FAIL of the script", brief)
        block.sent("task-1", "reviewer", "haiku").said("FAIL").write()  # the text is about an older block
        self.assertNotIn("test_x fails", last_resort.pick(str(block.folder), ["task-1"]).brief())

    def test_a_verdict_of_its_own_is_a_turn_when_the_provider_counted_none(self):
        block = Block().ladder("task-1", "haiku", "sonnet").write()
        log = block.folder / METRICS_LOG
        rows = [r for r in read_jsonl(str(log)) if r["id"] != block.devs()[1]]
        for left in (rows, []):  # only the session of the second run has no row, then none has one
            log.write_text("".join(json.dumps(r) + "\n" for r in left), encoding="utf-8")
            self.assertEqual(last_resort.case_of(block.folder, "task-1").case, CASE_LAST_RESORT)

    def test_a_fix_round_ran_only_when_each_of_its_tasks_had_a_dev(self):
        block = Block().round("fix-plan-test", "task-2")
        block.tasks.append("task-3")  # of the same round: no dev ever worked on it
        (block.folder / "task-3.md").write_text("# task-3: t\nAudit-fix: yes\n", encoding="utf-8")
        block.sent("final-test-2", "tester").said("FAIL")
        self.assertIn("no fixer runs: fix-plan-test;", last_resort.case_of(block.write().folder, "final-test-2").line)

    def used(self, ask, earlier, *resets, end=5.0, **extra):
        """-> the case of ASK, left open by a dev that gave up, after a last resort on EARLIER that ended at END; RESETS: (step, time) of the lead's, or of
        another one with the fields EXTRA."""
        block = Block().ladder("task-1", "haiku", "sonnet")
        block.evs += [{"ev": "retry", "task": task, "t": t, "manual": True, **extra} for task, t in resets]
        block.sent(ask, "examiner" if "exam" in ask else "merger" if "merge" in ask else "dev", "haiku").said("BLOCKED").write()
        fixer_metrics.record_run(str(block.folder), ask_ids=[earlier], start=1.0, end=end, status=FIX_FIXED, case=CASE_LAST_RESORT, rungs={})
        return last_resort.case_of(block.folder, ask)

    def test_there_is_one_last_resort_per_task_or_entry_whatever_comes_after_it(self):
        same = (("task-1", "task-1"), (f"{LOOK}-3", f"{LOOK}-3"), (f"{LOOK}-2", f"{LOOK}-3"), ("merge-fix-b1", "merge-b1"))
        later = (("pr-ready-2", "pr-ready"), ("final-test-2", "final-test"), (f"{LOOK}-2", LOOK))
        for ask, earlier in (*same, *later, ("merge-fix-task-3-2", "merge-fix-task-3")):
            with self.subTest(ask=ask, earlier=earlier):
                case = self.used(ask, earlier)
                self.assertEqual((case.case, case.missing), ("", False))
                self.assertIn("one last try failed", case.line)
        for ask, earlier in (("task-1", "task-11"), (LOOK + "-3", "audit-exam-L8-3"), ("merge-fix-b1", "merge-b11")):
            with self.subTest(ask=ask, earlier=earlier):
                self.assertNotIn("one last try failed", self.used(ask, earlier).line)

    def test_only_a_reset_by_the_lead_after_it_allows_another_one(self):
        self.assertIn("one last try failed", self.used("task-1", "task-1", ("task-1", 4.0)).line)
        self.assertIn("one last try failed", self.used("task-1", "task-1", ("task-2", 9.0)).line)
        self.assertNotIn("one last try failed", self.used("task-1", "task-1", ("task-1", 9.0)).line)
        self.assertIn("one last try failed", self.used("task-1", "task-1", ("task-1", 9.0), end=9.0).line)
        for extra in ({"note": f"{FIXER_RETRY_NOTE_PREFIX} r.md"}, {AGENT_RETRY_KEY: True}, {"from": "script"}):
            with self.subTest(extra):
                self.assertIn("one last try failed", self.used("task-1", "task-1", ("task-1", 9.0), **extra).line)


class StageCase(unittest.TestCase):
    """A stored block as the stage `s` of a project."""

    def stage(self, block, **fields):
        d = tracked_mkdtemp()
        Path(d, ".work").mkdir()
        block.folder = block.folder.rename(Path(d, ".work", "s"))
        return argparse.Namespace(dir=d, stage="s", **fields)


class MissingRungTest(StageCase):
    def rung(self, block, **turns):
        return dev_rung.missing_rung(self.stage(block.write(**turns)), "task-1", block.evs)

    def test_a_lower_rung_is_never_sent_once_a_higher_one_ran(self):
        for models, want in ((("haiku",), "sonnet"), (("sonnet",), None), (("sonnet", "haiku"), None), (("haiku", "sonnet"), None), (("opus",), None)):
            with self.subTest(models):
                self.assertEqual(self.rung(Block().ladder("task-1", *models)), want)

    def test_a_dev_that_gave_up_leads_to_the_next_rung_and_then_to_the_last_resort(self):
        block = Block().sent("task-1", "dev", "haiku").said("BLOCKED")
        self.assertEqual(self.rung(block), "sonnet")
        block = Block().sent("task-1", "dev", "haiku").said("ESCALATE").sent("task-1", "dev", "sonnet").said("ESCALATE")
        picked = last_resort.pick(str(block.write().folder), ["task-1"])
        self.assertEqual(picked.case, CASE_LAST_RESORT)
        self.assertIn("LAST RESORT", picked.brief())

    def test_an_empty_rung_that_was_repeated_already_is_not_sent_a_second_time(self):
        for models, want in ((("haiku", "sonnet"), "sonnet"), (("haiku", "sonnet", "sonnet"), None)):
            with self.subTest(models):
                block = Block().ladder("task-1", *models)
                silent = set(block.devs()[1:])
                block.evs = [{**e, "reason": NO_REPORT_REASON} if e["ev"] == "report" and e["id"] in silent else e for e in block.evs]
                self.assertEqual(self.rung(block, **dict.fromkeys(silent, 0)), want)

    def test_an_empty_rung_that_dev_rung_itself_sent_is_not_sent_again(self):
        for why, want in (("E1(b)", "sonnet"), (f"E1(a); {RUNG_MARK}: sonnet", None)):
            with self.subTest(why):
                block = Block().ladder("task-1", "haiku", "sonnet")
                last = block.devs()[-1]
                edits = {"dispatch": {"why": why}, "report": {"reason": NO_REPORT_REASON}}
                block.evs = [{**e, **edits[e["ev"]]} if e["id"] == last else e for e in block.evs]
                self.assertEqual(self.rung(block, **{last: 0}), want)

    def test_a_run_the_automatic_retry_gave_again_for_no_turn_is_not_sent_a_third_time(self):
        block = Block().ladder("task-1", "haiku")
        block.sent("task-1", "dev", "sonnet").said("BLOCKED", reason_code=CODE_NO_TURN)
        empty = block.devs()[-1]
        block.evs.append({"ev": "retry", "task": "task-1", "id": empty, "role": "dev", "reason_code": CODE_NO_TURN, "t": 1})
        block.ladder("task-1", "sonnet")
        again = block.devs()[-1]
        self.assertIsNone(self.rung(block, **{empty: 0}))
        self.assertEqual(last_resort.case_of(block.folder, "task-1").case, CASE_LAST_RESORT)
        block.evs = [{**e, "reason_code": CODE_NO_TURN} if e["ev"] == "report" and e["id"] == again else e for e in block.evs]
        self.assertIsNone(dev_rung.missing_rung(self.stage(block.write(**{empty: 0, again: 0})), "task-1", block.evs))

    def test_a_test_line_no_dev_can_help_goes_to_the_lead_without_a_run(self):
        for text, want in (("2 failed", "sonnet"), ("nobody knows this output", None), ("`x` exited 3:\nskipped/empty: zero tests detected", None)):
            with self.subTest(text):
                block = Block().ladder("task-1", "haiku")
                report = block.folder / "red.md"
                block.evs[-1]["file"] = str(report)
                report.write_text(text, encoding="utf-8")
                a = self.stage(block.write())
                block.evs[-1]["file"] = str(block.folder / "red.md")
                block.write()
                self.assertEqual(dev_rung.missing_rung(a, "task-1", block.evs), want)
                case = last_resort.case_of(block.folder, "task-1")
                self.assertEqual((case.case, case.missing), ("", want is not None))

    def test_a_run_whose_session_row_is_not_written_yet_is_no_empty_rung(self):
        block = Block().ladder("task-1", "haiku", "sonnet")
        last = block.devs()[-1]
        block.evs = [{**e, "reason": NO_REPORT_REASON} if e["ev"] == "report" and e["id"] == last else e for e in block.evs]
        d = self.stage(block.write(**{last: None})).dir
        ask = {"action": "ask_main", "message": "x"}
        for flying, rung, stops in ((frozenset(), "sonnet", False), (frozenset([last]), None, False)):
            a = argparse.Namespace(dir=d, stage="s", in_flight=flying)
            self.assertEqual((dev_rung.missing_rung(a, "task-1", block.evs), dev_rung.stops(a, "task-1", block.evs, ask)), (rung, stops))


class DueTest(StageCase):
    def test_the_driver_waits_for_the_fixer_only_while_the_hook_has_a_run_left(self):
        block, ask, _ = blocks()["examiner"]
        a = self.stage(block.write())
        self.assertFalse(last_resort.fixer_due(a, ask))  # no hook above it
        with mock.patch.dict("os.environ", {ENV_FIXER_CHILD: FIXER_CHILD_ON}):
            self.assertTrue(last_resort.fixer_due(a, ask))
            for _ in range(project(a.dir)["fixer"]["max_runs"]):
                self.assertTrue(last_resort.fixer_due(a, ask))
                fixer_metrics.record_run(str(block.folder), ask_ids=[ask], start=1.0, end=5.0, status=FIX_FIXED, case=CASE_PIPELINE)
            self.assertFalse(last_resort.fixer_due(a, ask))


class HookTest(unittest.TestCase):
    """The pause hook on such a block, with a stub driver and a stub fixer."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        Path(tmp.name, "fixer.md").write_text("---\nname: fixer\ndescription: x\nmodel: sonnet\neffort: medium\n---\n", encoding="utf-8")
        env = mock.patch.dict("os.environ", {ENV_AGENTS_DIR: tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def run_hook(self, block, asks, codes, status=FIX_FIXED, usage=None, driver=None):
        self.briefs: list[tuple[list[str], str]] = []

        def fixer(stage, runnable, reports, brief=""):
            self.briefs.append((list(runnable), brief))
            for ask in runnable if status else ():
                path = Path(report_path(stage, ask))
                path.parent.mkdir(exist_ok=True)
                path.write_text(f"ask id: {ask}\nstep: s\ncause: code\nstatus: {status}\nproof command: x\n", encoding="utf-8")
            return usage

        folder, err = str(block.folder), io.StringIO()
        with contextlib.redirect_stderr(err):
            code = fixer_hook.supervise(folder, folder, driver or (lambda: codes.pop(0)), fixer, lambda _f: asks, ON, record_to_stage)
        return code, err.getvalue()

    def test_it_gets_one_session_with_what_each_rung_did_then_the_lead_is_asked(self):
        block = Block().ladder("task-1", "haiku", "sonnet").write()
        code, err = self.run_hook(block, ["task-1"], [EXIT_BLOCKED, EXIT_BLOCKED])
        self.assertEqual((code, len(self.briefs)), (EXIT_BLOCKED, 1))
        self.assertIn("LAST RESORT", self.briefs[0][1])
        self.assertIn("haiku: a0, then FAIL of the script in r.md; sonnet: a4, then FAIL of the script in r.md", self.briefs[0][1])
        self.assertIn("the fixer's one last try failed", err)
        (row,) = fixer_metrics.read_runs(str(block.folder))
        self.assertEqual((row["case"], row["rungs"]), (CASE_LAST_RESORT, {"task-1": ["haiku", "sonnet"]}))
        self.assertEqual((row["model"], row["effort"]), ("sonnet", "medium"))

    def test_a_plan_over_the_limit_is_a_decision_and_starts_no_session(self):
        block = Block().write()
        (block.folder / BLOCKED_FILE).write_text(
            "TASKS.md has 41 tasks not yet started, the limit is 30 (setting max_tasks). The plan is kept\n", encoding="utf-8"
        )
        asks = fixer_hook.read_open_asks(str(block.folder))
        code, err = self.run_hook(block, asks, [EXIT_BLOCKED])
        self.assertEqual((code, self.briefs), (EXIT_BLOCKED, []))
        self.assertIn("nothing is broken: TASKS.md has 41 tasks not yet started, the limit is 30; start the run again to run the whole plan", err)
        (block.folder / BLOCKED_FILE).write_text("the state is broken\n", encoding="utf-8")
        self.run_hook(block, asks, [EXIT_BLOCKED, EXIT_OK])
        self.assertEqual(len(self.briefs), 1)  # any other block without a step is a fault of the pipeline as before

    def test_one_session_whatever_the_work_ends_in_after_it(self):
        """The retry after the session starts the history of the task over, so what comes then must not look like a first block."""
        look = f"{LOOK}-3"
        for kind, ask, role in (("red test", "task-1", "dev"), ("examiner", look, "examiner")):
            for verdict in ("BLOCKED", "ESCALATE", None):
                with self.subTest(kind, verdict=verdict):
                    block = blocks()[kind][0].write()
                    starts: list[int] = []

                    def driver(block=block, starts=starts, ask=ask, role=role, verdict=verdict):
                        starts.append(1)
                        if len(starts) > 1:
                            rid = f"n{len(starts)}"
                            log = str(block.folder / ORCH_LOG)
                            append_jsonl(log, {"ev": "dispatch", "id": rid, "task": ask, "role": role, "model": "haiku"})
                            if verdict:
                                append_jsonl(log, {"ev": "report", "id": rid, "task": ask, "role": role, "verdict": verdict, "file": "r.md", "reason": "x"})
                        return EXIT_BLOCKED

                    code, err = self.run_hook(block, [ask], [], driver=driver)
                    self.assertEqual((code, len(self.briefs), len(starts)), (EXIT_BLOCKED, 1, 2), err)
                    self.assertEqual([r["case"] for r in fixer_metrics.read_runs(str(block.folder))], [CASE_LAST_RESORT])

    def test_a_try_without_a_report_gets_no_extra_attempt(self):
        code, _ = self.run_hook(Block().ladder("task-1", "haiku", "sonnet").write(), ["task-1"], [EXIT_BLOCKED], status="")
        self.assertEqual((code, len(self.briefs)), (EXIT_BLOCKED, 1))

    def test_the_model_that_answered_goes_before_the_one_of_the_agent_file(self):
        block = Block().ladder("task-1", "haiku", "sonnet").write()
        self.run_hook(block, ["task-1"], [EXIT_BLOCKED, EXIT_OK], usage={"model": "claude-sonnet-9"})
        self.assertEqual(fixer_metrics.read_runs(str(block.folder))[0]["model"], "claude-sonnet-9")

    def test_a_pipeline_fault_goes_first_and_alone(self):
        block = Block().ladder("task-1", "haiku", "sonnet").sent("task-2", "architect").said("BLOCKED").write()
        code, _ = self.run_hook(block, ["task-1", "task-2"], [EXIT_BLOCKED, EXIT_OK])
        self.assertEqual((code, self.briefs), (EXIT_OK, [(["task-2"], "")]))
        (row,) = fixer_metrics.read_runs(str(block.folder))
        self.assertEqual((row["case"], "rungs" in row), (CASE_PIPELINE, False))

    def test_a_failed_try_stops_the_run_but_not_for_an_entry_that_lands_as_not_met(self):
        for kind, codes, want in (("red test", [EXIT_BLOCKED], EXIT_BLOCKED), ("examiner", [EXIT_BLOCKED, EXIT_OK], EXIT_OK)):
            with self.subTest(kind):
                block, ask, _ = blocks()[kind]
                self.assertEqual(self.run_hook(block.write(), [ask], codes, FIX_NEEDS_LEAD)[0], want)


class Sessions(FixRoundDrive):
    """A driven stage that keeps the session rows a real run writes."""

    def answer(self, d, text):
        append_jsonl(str(Path(self.d, ".work/s", METRICS_LOG)), {"ev": "session", "id": d["id"], "agent": d["agent"], "model": d["model"], "turns": 4})
        return super().answer(d, text)


class SendBackTest(Sessions, unittest.TestCase):
    """A task whose review never passes, in the real driver."""

    def setUp(self):
        super().setUp()
        real = self.plain_answer
        self.plain_answer = lambda d: "VERDICT: FAIL\na.py:1 loses a row" if self.step_of(d) == "task-1" and d["agent"] == "reviewer" else real(d)

    def devs(self):
        evs = read_jsonl(str(Path(self.d, ".work/s", ORCH_LOG)))
        return [e for e in evs if e["ev"] == "dispatch" and e["task"] == "task-1" and e["role"] == "dev"]

    def test_a_full_ladder_stops_without_another_run(self):
        order, _ = self.drive()
        self.assertEqual(order[-1], "ask_main")
        self.assertEqual({e["model"] for e in self.devs()}, {"haiku", "sonnet"})
        self.assertFalse([e for e in self.devs() if RUNG_MARK in str(e.get("why"))])
        self.assertEqual(last_resort.case_of(Path(self.d, ".work/s"), "task-1").case, CASE_LAST_RESORT)

    def test_a_haiku_that_gives_up_without_a_mark_goes_to_sonnet_once(self):
        real = self.plain_answer
        self.plain_answer = lambda d: f"VERDICT: BLOCKED\nno idea {KEY}" if self.step_of(d) == "task-1" and d["agent"] == "dev" else real(d)
        order, _ = self.drive()
        self.assertEqual(order[-1], "ask_main")
        self.assertEqual([e["model"] for e in self.devs()][-1], "sonnet")
        self.assertEqual([RUNG_MARK in str(e.get("why")) for e in self.devs()].count(True), 1)
        (again,) = [e for e in self.devs() if RUNG_MARK in str(e.get("why"))]
        self.assertEqual(again["model"], "sonnet")
        (path,) = Path(self.d, ".work/s").rglob(f"reviews-all-task-1-{again['id']}.md")
        self.assertIn("no idea", path.read_text(encoding="utf-8"))
        self.assertNotIn(KEY, path.read_text(encoding="utf-8"))
        self.assertIn("- haiku: ", path.read_text(encoding="utf-8"))
        self.assertEqual(last_resort.case_of(Path(self.d, ".work/s"), "task-1").case, CASE_LAST_RESORT)

    def test_a_plan_gap_the_architect_did_not_confirm_goes_to_sonnet_and_then_to_the_last_resort(self):
        """A dev's own words start no fixer session before Sonnet ran: the architect left the task file as it was, with either verdict."""
        gap = "VERDICT: ESCALATE\nESCALATE: PLAN GAP: other: the plan is wrong"
        real = self.plain_answer
        for verdict in ("DONE", "BLOCKED"):
            with self.subTest(verdict):
                said = {"dev": gap, "architect": f"VERDICT: {verdict}\nthe task file is right"}
                with mock.patch.object(self, "plain_answer", side_effect=lambda d, said=said: said.get(d["agent"]) or real(d)):
                    order, _ = self.drive()
                self.assertEqual(order[-1], "ask_main")
                self.assertEqual(self.devs()[-1]["model"], "sonnet")
                self.assertEqual(last_resort.case_of(Path(self.d, ".work/s"), "task-1").case, CASE_LAST_RESORT)
                self.go("retry", "--step", "task-1")


class LastLookTest(Sessions, LookDrive, unittest.TestCase):
    """An entry whose proof script still shows the fault after the extra round, below the hook."""

    def test_the_fixer_is_asked_once_before_the_entry_lands_as_not_met(self):
        last = f"{LOOK}-3"
        Path(self.d, "broken").touch()
        for task, name in (("task-1", "total.py"), ("task-2", "store.py")):
            (self.stage / "patches").mkdir(exist_ok=True)
            (self.stage / "patches" / f"{task}.patch").write_text(
                f"diff --git a/{name} b/{name}\n--- a/{name}\n+++ b/{name}\n@@ -1 +1 @@\n-x\n+y\n", encoding="utf-8"
            )
        (self.stage / "TASKS.md").write_text(
            "# s\n\nflags: no-docs no-index no-retro\nGraph: depends\n\n## Tasks\n- task-1 L8 a - review: task\n\n## Graph\n", encoding="utf-8"
        )
        (self.stage / "task-1.md").write_text("# task-1: L8 the total\nTest: x\nDone: y\n", encoding="utf-8")
        with mock.patch.dict("os.environ", {ENV_FIXER_CHILD: FIXER_CHILD_ON}):
            order, message = self.look()
            self.assertEqual((order[-1], last in message), ("ask_main", True))
            picked = last_resort.pick(str(self.stage), [last])
            self.assertEqual((picked.asks, picked.lands_anyway()), ([last], True))
            fixer_metrics.record_run(str(self.stage), ask_ids=[last], start=1.0, end=9e12, status=FIX_NEEDS_LEAD, **picked.fields())
            order, message = self.drive()
        self.assertIn("NOT MET: L7", message)
        self.assertNotIn(last, order)


if __name__ == "__main__":
    unittest.main()
