"""A fix plan answers every blocking finding of its round by id and holds one task of small notes; a re-audit closes an earlier finding only by its id."""

import argparse
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_intake, fix_cover
from pipeline.configuration import REAUDIT_OLDER_HEADING
from pipeline.util import read_jsonl
from tests.orch_harness import start_index_patch, stop_index_patch
from tests.support.entry_stage import FAULT, FixRoundDrive, audit_report, fixed, report

W1 = ("W1", "wrong", "exam mode keeps the open quiz")
R1 = ("R1", "risky", "a page run shows on another tab")
NIT = ("", "nit", "a comment names the old tab")
BARE = "VERDICT: FIXES\n- S1 high (ran): a joint audit drops the security items\n"


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


def row(audit, name, severity="wrong"):
    return {"id": name, "audit": audit, "severity": severity, "place": "a.py:3", "text": "x"}


def dispatch(task, *asked):
    return {"ev": "dispatch", "task": task, "id": task, "findings_asked": list(asked)}


class CoverProblemsTest(unittest.TestCase):
    ROWS = (row("audit-sec", "S1"), row("audit-arch", "W1"), row("audit-arch", "R1", "risky"))

    def problems(self, *heads, evs=(), asked=ROWS, step="fix-plan-1"):
        texts = {f"task-{i}": f"# task-{i}: fix\n{head}\nTest: x\nDone: y\n" for i, head in enumerate(heads, 2)}
        return fix_cover.cover_problems("/nowhere", "s", [dispatch(step, *asked), *evs], step, texts)

    def test_a_plan_that_names_the_audit_but_not_each_finding_is_refused(self):
        probs = self.problems("Answers: audit-sec/S1, audit-arch/W1")
        self.assertEqual(len(probs), 1, probs)
        self.assertTrue(probs[0].startswith("fix-cover: no fix task has `Answers: audit-arch/R1`"), probs)
        self.assertEqual(len(self.problems("Answers: audit-sec, audit-arch")), 3)

    def test_the_usual_ways_to_write_the_ids_count(self):
        for head in (
            "Answers: audit-sec/S1, audit-arch/W1, audit-arch/R1",
            "Answers: `audit-sec/S1`, `audit-arch/W1`, R1",
            "Answers: audit-sec S1, audit-arch W1, R1",
            "Answers: audit-sec-2/S1, audit-arch-2/W1, audit-arch-opus/R1",
            "Answers: S1, W1, R1",
        ):
            with self.subTest(head=head):
                self.assertEqual(self.problems(head), [])

    def test_an_id_two_audits_have_needs_its_audit(self):
        asked = (row("audit-sec", "S1"), row("audit-arch", "S1"))
        self.assertEqual(len(self.problems("Answers: S1", asked=asked)), 2)
        self.assertEqual(len(self.problems("Answers: audit-sec/S1", asked=asked)), 1)

    def test_an_id_that_only_starts_like_another_answers_nothing(self):
        self.assertEqual(len(self.problems("Answers: audit-sec/S10", asked=(row("audit-sec", "S1"),))), 1)

    def test_a_finding_the_report_drops_with_a_reason_is_answered(self):
        said = {"ev": "report", "task": "fix-plan-1", "findings_dropped": [{"id": "audit-sec/S1", "reason": "never read from input"}]}
        self.assertEqual(self.problems("Answers: W1, R1", evs=[said]), [])
        self.assertEqual(fix_cover.drops_of([dispatch("fix-plan-1"), said], "fix-plan-1", list(self.ROWS)), {"audit-sec/S1": "never read from input"})

    def test_an_audit_the_owner_skips_asks_no_more_until_it_runs_again(self):
        skip = {"ev": "skip", "task": "audit-arch"}
        self.assertEqual(self.problems("Answers: S1", evs=[skip]), [])
        self.assertEqual(len(self.problems("Answers: S1", evs=[skip, {"ev": "retry", "task": "audit-arch"}])), 2)

    def test_a_plan_with_no_task_leaves_each_listed_finding_open(self):
        self.assertEqual(len(self.problems()), 3)
        self.assertEqual(self.problems(asked=(row("audit-sec", "ALL"),)), [])  # nothing to name: the re-audit judges the report again

    def test_a_report_without_a_list_is_answered_by_the_name_of_its_audit(self):
        self.assertEqual(self.problems("Answers: audit-sec", asked=(row("audit-sec", "ALL"),)), [])

    def test_one_task_may_name_no_finding_and_not_two(self):
        real = "Answers: S1, W1, R1"
        self.assertEqual(self.problems(real, "Answers: s-a1#0, s-a2#0"), [])
        (problem,) = self.problems(real, "Answers: s-a1#0", "")
        self.assertTrue(problem.startswith("fix-notes: task-3, task-4 name no blocking finding"), problem)
        self.assertIn("cs-plan drop-task --stage s", problem)

    def test_a_round_whose_brief_asked_for_nothing_is_not_judged(self):
        old = {"ev": "dispatch", "task": "fix-plan-1", "cover_asked": True}
        self.assertEqual(fix_cover.cover_problems("/nowhere", "s", [old], "fix-plan-1", {"task-2": "", "task-3": ""}), [])


class FixRoundStageTest(FixRoundDrive, unittest.TestCase):
    """The driver from the audits to the end of the stage, with fake agents. The first class of plan here comes from a real round: six real findings left open, a
    task per note."""

    def plain_answer(self, d):
        self.briefs = {**getattr(self, "briefs", {}), self.step_of(d): d["prompt"]}
        return super().plain_answer(d)

    def events(self, **match):
        log = read_jsonl(f"{self.d}/.work/s/orch.jsonl")
        return [e for e in log if all(e.get(key) == value for key, value in match.items())]

    def notes(self, *severities):
        folder = Path(self.d, ".work/s/nits")
        folder.mkdir()
        items = [{"severity": s, "file": "a.py", "line": n, "text": f"note {n}"} for n, s in enumerate(severities)]
        (folder / "s-a9.json").write_text(json.dumps(items), encoding="utf-8")
        return [f"s-a9#{n}" for n in range(len(severities))]

    def test_a_plan_of_the_notes_alone_is_written_again_with_the_findings(self):
        ids = self.notes(*["nit"] * 12)
        said = [{"id": i, "answer": "fix", "reason": "small"} for i in ids]
        first = [(f"task-{n}", f"note {n}", f"Answers: {i}") for n, i in enumerate(ids, 10)]
        self.plans = {"fix-plan-1": [first, ("task-30", "close the quiz", "Answers: audit-arch/W1, audit-arch/R1")]}
        order, message = self.drive({"audit-arch": [audit_report("FIXES", W1, R1, nits_answers=said)]})
        self.assertEqual(order[-1], "ask_main", order)  # twelve tasks of notes are still there
        self.assertEqual(order.count("fix-plan-1"), 3)
        self.assertEqual([step for step in order if step.startswith("task-1") and step != "task-1"], [])
        self.assertNotIn("fix-cover:", message)
        self.assertIn("fix-notes: task-10, task-11", message)
        retry, _ = self.events(ev="retry", task="fix-plan-1")
        self.assertIn("audit-arch/W1", retry["note"])
        self.assertIn("audit-arch/R1", retry["note"])

    def test_the_findings_and_one_sweep_task_run_once(self):
        ids = self.notes("nit", "nit", "nit")
        said = [{"id": i, "answer": "fix", "reason": "small"} for i in ids]
        plan = [("task-3", "close the quiz", "Answers: audit-arch/W1, audit-arch/R1"), ("task-4", "sweep", f"Answers: {', '.join(ids[:2])}")]
        self.plans = {"fix-plan-1": [plan]}
        order, message = self.drive({"audit-arch": [audit_report("FIXES", W1, R1, NIT, nits_answers=said)]})
        self.assertEqual((order.count("fix-plan-1"), order.count("audit-arch-2")), (1, 1), message)
        self.assertNotIn("fix-plan-2", order)
        brief = self.briefs["fix-plan-1"]
        self.assertIn("- `audit-arch/W1` (wrong, a.py:3): exam mode keeps the open quiz", brief)
        self.assertIn("ONE sweep task", brief)
        self.assertLess(brief.index("audit-arch/R1"), brief.index("s-a9#0"))
        self.assertNotIn("a comment names the old tab", brief)
        self.assertEqual(audit_intake.settled_nits(self.d, "s"), set(ids[:2]))  # the one no task names is left for the finish

    def test_an_older_defect_may_have_a_task_of_its_own(self):
        ids = self.notes("nit", "inherited")
        said = [{"id": i, "answer": "fix", "reason": "real"} for i in ids]
        plan = [("task-3", "quiz", "Answers: W1"), ("task-4", "sweep", f"Answers: {ids[0]}"), ("task-5", "old defect", f"Answers: {ids[1]}")]
        self.plans = {"fix-plan-1": [plan]}
        order, message = self.drive({"audit-arch": [audit_report("FIXES", W1, nits_answers=said)]})
        self.assertEqual(order.count("fix-plan-1"), 1, message)

    def test_a_round_of_notes_alone_gets_one_sweep(self):
        ids = self.notes("nit", "nit")
        said = [{"id": i, "answer": "fix", "reason": "small"} for i in ids]
        self.plans = {"fix-plan-1": [("task-3", "sweep", f"Answers: {', '.join(ids)}")]}
        order, message = self.drive({"audit-arch": [audit_report("CLEAN", nits_answers=said)]})
        self.assertEqual(order.count("fix-plan-1"), 1, message)
        self.assertIn("audit-arch-2", order)
        self.assertEqual(self.events(ev="report", task="audit-arch")[0]["open_findings"], [])

    def test_a_plan_that_drops_every_finding_with_a_reason_goes_to_the_re_audit(self):
        drop = (
            "VERDICT: DONE\n\n```json status\n" + json.dumps({"verdict": "DONE", "dropped": [{"id": "audit-arch/W1", "reason": "the gate holds"}]}) + "\n```\n"
        )
        order, message = self.drive({"audit-arch": [audit_report("FIXES", W1)], "fix-plan-1": [drop]})
        self.assertEqual(order.count("fix-plan-1"), 1, message)
        self.assertIn("`W1`: the gate holds", self.briefs["audit-arch-2"])

    def test_a_plan_that_answers_nothing_three_times_asks_the_lead_and_a_skip_goes_on(self):
        order, message = self.drive({"audit-arch": [audit_report("FIXES", W1)]})
        self.assertEqual((order.count("fix-plan-1"), order[-1]), (3, "ask_main"))
        self.assertIn("fix-cover:", message)
        self.go("skip", "--step", "fix-plan-1")
        self.assertIn("audit-arch-2", self.drive()[0])

    def test_a_clean_re_audit_cannot_leave_an_earlier_finding_out(self):
        self.plans = {
            "fix-plan-1": [("task-3", "quiz", "Answers: W1, R1")],
            "fix-plan-2": [("task-4", "tab", "Answers: audit-arch/R1")],
        }
        again = audit_report("CLEAN", earlier=fixed([{"id": "W1"}]))
        order, message = self.drive({"audit-arch": [audit_report("FIXES", W1, R1)], "audit-arch-2": [again]})
        self.assertIn("fix-plan-2", order, message)
        (second,) = self.events(ev="report", task="audit-arch-2")
        self.assertEqual((second["verdict"], [r["id"] for r in second["open_findings"]]), ("FIXES", ["R1"]))
        self.assertIn("R1", second["reason"])
        self.assertIn(R1[2], self.briefs["fix-plan-2"])
        self.assertNotIn("audit-arch/W1", self.briefs["fix-plan-2"])
        self.assertIn("audit-arch-3", order)
        self.assertNotIn("ask_main", order[:-1])

    def test_a_finding_open_after_the_last_round_asks_the_lead(self):
        self.plans = {"fix-plan-1": [("task-3", "quiz", "Answers: W1")], "fix-plan-2": [("task-4", "quiz", "Answers: W1")]}
        still = audit_report("CLEAN", earlier=fixed([{"id": "W1"}], "open"))
        order, message = self.drive({"audit-arch": [audit_report("FIXES", W1)], "audit-arch-2": [still], "audit-arch-3": [still]})
        self.assertEqual(order[-2:], ["audit-arch-3", "ask_main"])
        self.assertIn("W1", message)

    def test_a_wrong_finding_is_closed(self):
        self.plans = {"fix-plan-1": [("task-3", "quiz", "Answers: W1")]}
        said = audit_report("CLEAN", earlier=fixed([{"id": "W1"}], "wrong finding"))
        order, _ = self.drive({"audit-arch": [audit_report("FIXES", W1)], "audit-arch-2": [said]})
        self.assertNotIn("fix-plan-2", order)

    def test_a_report_without_a_list_still_has_to_be_answered(self):
        self.plans = {"fix-plan-1": [("task-3", "tidy a name", ""), ("task-3", "keep the security items", "Answers: audit-arch")]}
        order, message = self.drive({"audit-arch": [BARE]})
        first = order.index("fix-plan-1")
        self.assertEqual(order[first : first + 3], ["fix-plan-1", "fix-plan-1", "task-3"], message)

    def test_the_brief_of_an_audit_round_never_says_to_plan_nothing_for_an_old_report(self):
        self.plans = {"fix-plan-1": [("task-3", "quiz", "Answers: W1")]}
        self.drive({"audit-arch": [audit_report("FIXES", W1)]})
        self.assertNotIn("reply DONE, not BLOCKED", self.briefs["fix-plan-1"])

    def test_an_examiner_finding_is_answered_by_id_or_dropped(self):
        self.plans = {"fix-plan-1": [("task-3", "L7: keep the rows", ""), ("task-3", "L7: keep the rows", "Answers: audit-exam-L7/E1")]}
        order, message = self.drive({"audit-exam-L7": [report("partly met", FAULT, word="FIXES")]})
        self.assertEqual(order.count("fix-plan-1"), 2, message)
        self.assertIn("audit-exam-L7-2", order)

    def test_a_dropped_examiner_finding_needs_no_task_for_its_entry(self):
        drop = "VERDICT: DONE\n\n```json status\n" + json.dumps({"verdict": "DONE", "dropped": [{"id": "audit-exam-L7/E1", "reason": "as asked"}]}) + "\n```\n"
        order, message = self.drive({"audit-exam-L7": [report("partly met", FAULT, word="FIXES")], "fix-plan-1": [drop]})
        self.assertEqual(order.count("fix-plan-1"), 1, message)
        self.assertIn("audit-exam-L7-2", order)

    def test_a_second_look_that_leaves_the_fault_out_asks_the_lead(self):
        self.plans = {"fix-plan-1": [("task-3", "L7: keep the rows", "Answers: audit-exam-L7/E1")]}
        order, message = self.drive({"audit-exam-L7": [report("partly met", FAULT, word="FIXES")], "audit-exam-L7-2": [report("met")]})
        self.assertEqual(order[-1], "ask_main")
        self.assertIn("E1", message)


OLD_S1 = "- S1 high: a joint audit drops the security items\n"
SMALL_S1 = ("S1", "nit", "SQL injection")


def in_text(word, text, *found, **keys):
    """-> an audit report whose main section holds TEXT, with the status block of FOUND."""
    return audit_report(word, *found, **keys).replace("summary\n", f"summary\n\n{text}\n", 1)


class LostFindingTest(FixRoundDrive, unittest.TestCase):
    """A real finding that a report names and its list does not hold, or that a later pass of the audit leaves out, does not end as CLEAN."""

    def reports(self, step):
        return [e for e in read_jsonl(f"{self.d}/.work/s/orch.jsonl") if e["ev"] == "report" and e["task"] == step]

    def test_an_old_finding_without_an_id_moved_to_the_older_files_still_blocks(self):
        self.plans = {
            "fix-plan-1": [("task-3", "sec", "Answers: audit-arch")],
            "fix-plan-2": [("task-4", "sec again", "Answers: audit-arch")],
        }
        moved = f"VERDICT: FIXES\nsummary\n\n{REAUDIT_OLDER_HEADING}\n- S1 high: a joint audit drops the security items, not fixed\n"
        order, message = self.drive({"audit-arch": [f"VERDICT: FIXES\nsummary\n\n{OLD_S1}"], "audit-arch-2": [moved]})
        self.assertEqual(self.reports("audit-arch-2")[0]["verdict"], "FIXES", message)
        self.assertIn("fix-plan-2", order)
        self.assertIn("audit-arch-3", order)

    def test_the_re_audit_of_an_old_report_is_told_to_go_through_its_findings_and_may_close_them(self):
        self.plans = {"fix-plan-1": [("task-3", "sec", "Answers: audit-arch")]}
        briefs = {}
        plain = self.plain_answer
        self.plain_answer = lambda d: (briefs.update({self.step_of(d): d["prompt"]}), plain(d))[1]
        order, _ = self.drive({"audit-arch": [f"VERDICT: FIXES\nsummary\n\n{OLD_S1}"], "audit-arch-2": ["VERDICT: CLEAN\nall fixed\n"]})
        self.assertNotIn("fix-plan-2", order)
        steps = [e for e in read_jsonl(f"{self.d}/.work/s/orch.jsonl") if e["ev"] == "dispatch" and e["task"] == "audit-arch-2"]
        self.assertEqual([r["id"] for r in steps[0]["findings_asked"]], ["ALL"])

    def test_the_opus_rerun_cannot_leave_out_a_finding_of_the_first_pass(self):
        self.plans = {"fix-plan-1": [("task-3", "quiz", "Answers: audit-arch/W1")]}
        first = audit_report("ESCALATE", W1, unchecked=["the parser"])
        order, message = self.drive({"audit-arch": [first], "audit-arch-opus": ["VERDICT: CLEAN\nthe rest is fine\n"]})
        self.assertIn("audit-arch-opus", order)
        self.assertIn("fix-plan-1", order, message)
        (event,) = self.reports("audit-arch-opus")
        self.assertEqual((event["verdict"], [r["id"] for r in event["open_findings"]]), ("FIXES", ["W1"]))

    def test_the_opus_rerun_may_close_a_finding_of_the_first_pass(self):
        first = audit_report("ESCALATE", W1)
        order, _ = self.drive({"audit-arch": [first], "audit-arch-opus": [audit_report("CLEAN", earlier=fixed([{"id": "W1"}], "wrong finding"))]})
        self.assertNotIn("fix-plan-1", order)

    def test_a_blocked_opus_rerun_does_not_forget_the_first_pass(self):
        steps = self.to_audits()
        for step, d in steps.items():
            self.answer(d, audit_report("ESCALATE", W1) if step == "audit-arch" else self.plain_answer(d))
        self.answer(self.batch()[0], "VERDICT: BLOCKED\nno tool\n")
        self.go("retry", "--step", "audit-arch-opus")
        (again,) = self.batch()
        self.assertEqual([r["id"] for r in self.asked(again)], ["W1"])
        self.assertIn(W1[2], again["prompt"])

    def test_a_blocker_that_the_list_calls_a_nit_keeps_the_verdict(self):
        self.plans = {"fix-plan-1": [("task-3", "sql", "Answers: audit-arch")]}
        order, message = self.drive({"audit-arch": [in_text("FIXES", "- S1 high blocker: SQL injection", SMALL_S1)]})
        self.assertIn("fix-plan-1", order, message)
        self.assertEqual(self.reports("audit-arch")[0]["verdict"], "FIXES")

    def test_a_blocker_beside_a_listed_one_is_asked_too(self):
        steps = self.to_audits()
        self.answer(steps["audit-arch"], in_text("FIXES", "- S1 high blocker: SQL injection", W1, SMALL_S1))
        self.assertEqual([r["id"] for r in self.reports("audit-arch")[0]["open_findings"]], ["W1", "S1"])

    def test_a_first_pass_that_runs_again_answers_what_it_left_open(self):
        steps = self.to_audits()
        for step, d in steps.items():
            self.answer(d, audit_report("FIXES", W1) if step == "audit-arch" else self.plain_answer(d))
        self.go("retry", "--step", "audit-arch")
        (again,) = self.batch()
        self.assertEqual((self.step_of(again), [r["id"] for r in self.asked(again)]), ("audit-arch", ["W1"]))


class InstalledMidRoundTest(FixRoundDrive, unittest.TestCase):
    """The tools change while a stage is in its fix phase: a session the older version started is held to nothing new, and the next one reads the old reports."""

    def forget(self, *fields):
        path = Path(self.d, ".work/s/orch.jsonl")
        old = [{key: value for key, value in e.items() if key not in fields} for e in read_jsonl(str(path))]
        path.write_text("".join(json.dumps(e) + "\n" for e in old), encoding="utf-8")

    def first_plan(self, body):
        steps = self.to_audits()
        for step, d in steps.items():
            self.answer(d, body if step == "audit-arch" else self.plain_answer(d))
        return self.batch()[0]

    def test_a_plan_an_older_version_asked_for_passes_and_its_re_audit_runs(self):
        plan = self.first_plan(audit_report("FIXES", ("", *W1[1:])))
        self.forget("findings_asked", "open_findings")
        self.add_task("task-3", "note", "Answers: audit-arch")
        self.add_task("task-4", "note", "Answers: audit-arch")
        self.answer(plan, "VERDICT: DONE")
        order, message = self.drive()
        self.assertEqual({"task-3", "task-4", "audit-arch-2"} - set(order), set(), message)
        self.assertNotIn("fix-plan-1", order)

    def test_a_re_audit_an_older_version_started_may_say_clean(self):
        plan = self.first_plan(audit_report("FIXES", W1))
        self.add_task("task-3", "quiz", "Answers: audit-arch/W1")
        self.answer(plan, "VERDICT: DONE")
        while (ds := self.batch())[0]["agent"] != "arch-auditor":
            for d in ds:
                self.answer(d, self.plain_answer(d))
        self.forget("findings_asked")
        self.assertEqual(self.answer(ds[0], "VERDICT: CLEAN\nall fixed\n")["verdict"], "CLEAN")

    def test_a_plan_over_an_old_report_gets_an_id_for_each_finding(self):
        self.first_plan(audit_report("FIXES", ("", *W1[1:]), R1, NIT))
        self.forget("findings_asked", "open_findings")
        a = argparse.Namespace(dir=self.d, stage="s")
        found = audit_intake.open_rows(a, read_jsonl(f"{self.d}/.work/s/orch.jsonl"), "audit-arch")
        self.assertEqual([(r["id"], r["severity"]) for r in found], [("F1", "wrong"), ("R1", "risky")])


if __name__ == "__main__":
    unittest.main()
