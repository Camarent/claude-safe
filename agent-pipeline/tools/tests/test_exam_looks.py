"""The examiner sessions of a stage (exam_looks): one holds several entries, each entry keeps its own step and verdict, and none is met unexamined."""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import exam_looks
from pipeline.configuration.exam_batches import EXAM_PACK_STEP, EXAM_TRIAGE_KEY
from pipeline.util import append_event, read_jsonl
from tests.orch_harness import start_index_patch, stop_index_patch
from tests.support.entry_stage import FAULT, L7, L8, EntryStage, FixRoundDrive, report

ONE, TWO = "audit-exam-L7", "audit-exam-L8"
OTHER = {**FAULT, "text": "total.py sum: one row is left out"}


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


class LooksStage(EntryStage):
    def log(self, **match):
        return [e for e in read_jsonl(f"{self.d}/.work/s/orch.jsonl") if all(e.get(k) == v for k, v in match.items())]

    def to_pack(self):
        """Runs the stage up to its last phase, and answers the other audits. -> the dispatch of the pack step."""
        self.flags("no-docs", "no-docs no-audit")
        self.base()
        while True:
            for d in self.batch():
                if self.step_of(d) == EXAM_PACK_STEP:
                    return d
                self.answer(d, f"VERDICT: {'PASS' if d['agent'] == 'tester' else 'DONE'}")

    def to_session(self):
        """-> the one dispatch of the first examiner session."""
        self.answer(self.to_pack(), "VERDICT: DONE")
        (session,) = self.batch()
        return session

    def held(self, ds):
        return [(self.step_of(d), list(self.looks(d))) for d in ds if self.looks(d)]


class SessionTest(LooksStage, unittest.TestCase):
    def test_no_session_starts_before_the_packs_are_made(self):
        self.to_pack()
        self.assertEqual(self.go("next")["action"], "ask_main")  # the pack step never reported
        self.assertEqual(self.log(ev="dispatch", role="examiner"), [])

    def test_one_session_holds_both_entries(self):
        d = self.to_session()
        self.assertEqual((d["agent"], d["model"], self.step_of(d), list(self.looks(d))), ("examiner", "sonnet", "exam-s1", [ONE, TWO]))
        for entry in ("L7", "L8"):
            self.assertIn(
                f"- {entry}: the file `{Path(self.d).resolve()}/.work/s/audits/exam-part-audit-exam-{entry}.md`",
                d["prompt"].replace(self.d, str(Path(self.d).resolve())),
            )

    def test_a_failed_pack_step_stops_nothing(self):
        self.answer(self.to_pack(), "VERDICT: FAIL\nno git\n")
        self.assertEqual(self.held(self.batch()), [("exam-s1", [ONE, TWO])])

    def test_a_stage_with_one_entry_runs_one_session_with_the_entry_in_its_brief(self):
        Path(self.d, ".work/s/feedback/entries.md").write_text(L7 + "\n", encoding="utf-8")
        d = self.to_session()
        self.assertEqual(list(self.looks(d)), [ONE])
        self.assertIn(L7, d["prompt"])
        self.assertNotIn("entries:", d["prompt"])
        self.examine(d, {})
        (take,) = self.batch()
        self.assertEqual((self.step_of(take), self.take(take)["verdict"]), (ONE, "CLEAN"))

    def test_each_entry_gets_the_verdict_and_findings_of_its_own_report(self):
        self.examine(self.to_session(), {ONE: [report("met")], TWO: [report("partly met", OTHER, word="FIXES")]})
        for d in self.batch():
            self.assertEqual(d["agent"], "script")
            self.take(d)
        events = {e["task"]: e for e in self.log(ev="report", role="examiner") if e["task"].startswith("audit-exam-")}
        self.assertEqual({k: e["verdict"] for k, e in events.items()}, {ONE: "CLEAN", TWO: "FIXES"})
        self.assertNotIn("open_findings", events[ONE])
        self.assertEqual([r["text"] for r in events[TWO]["open_findings"]], [OTHER["text"]])
        self.assertIn(OTHER["text"], Path(self.d, ".work/s/audits/audit-exam-L8.md").read_text(encoding="utf-8"))

    def test_an_entry_the_session_did_not_reach_goes_to_the_next_one_and_is_not_met(self):
        got = self.examine(self.to_session(), {}, reached=[ONE])
        self.assertEqual(got["verdict"], "DONE")
        ds = self.batch()
        self.assertEqual(self.held(ds), [("exam-s2", [TWO])])
        self.assertEqual([self.step_of(d) for d in ds if not self.looks(d)], [ONE])
        self.assertEqual(self.log(ev="report", task=TWO), [])

    def test_a_stage_does_not_go_on_while_an_entry_is_not_examined(self):
        """A session that leaves the same entry out again and again ends with the lead, never with the next phase."""
        d = self.to_session()
        for _ in range(8):
            self.examine(d, {}, reached=[ONE])
            r = self.go("next")
            if r["action"] != "dispatch":
                break
            for x in r["dispatches"]:
                if self.looks(x):
                    d = x
                else:
                    self.take(x)
        self.assertEqual(r["action"], "ask_main", r)
        self.assertIn("exam-s", r["message"])
        self.assertEqual(self.log(ev="report", task=TWO), [])

    def test_a_session_that_died_keeps_the_reports_it_wrote(self):
        d = self.to_session()
        event = self.event_of(d)
        Path(self.d, f".work/s/reports/exam-block-{d['id']}-{ONE}.md").write_text(report("partly met", FAULT, word="FIXES"), encoding="utf-8")
        append_event(f"{self.d}/.work/s/orch.jsonl", {"ev": "retry", "task": event["task"], "role": "examiner", "id": d["id"], "note": "died", "stale": True})
        ds = self.batch()
        self.assertEqual(self.held(ds), [("exam-s1", [TWO])])
        (take,) = [x for x in ds if not self.looks(x)]
        self.assertEqual((self.step_of(take), self.take(take)["verdict"]), (ONE, "FIXES"))

    def test_a_session_without_any_report_runs_once_more_then_asks_the_lead(self):
        first = self.examine(self.to_session(), {}, reached=[])
        self.assertTrue(first["retry"], first)
        (again,) = self.batch()
        self.assertEqual(self.held([again]), [("exam-s1", [ONE, TWO])])
        self.examine(again, {}, reached=[])
        r = self.go("next")
        self.assertEqual(r["action"], "ask_main", r)
        self.assertEqual(self.log(ev="report", task=ONE), [])

    def test_a_retried_entry_is_examined_again_and_the_other_is_not(self):
        self.examine(self.to_session(), {})
        for d in self.batch():
            self.take(d)
        self.go("retry", "--step", ONE)
        self.assertEqual(self.held(self.batch()), [("exam-s2", [ONE])])

    def test_a_cut_script_step_takes_the_same_block_again(self):
        """The driver stopped between the session and its look: the paid examination stands."""
        self.examine(self.to_session(), {})
        (one, two) = self.batch()
        self.take(two)
        append_event(f"{self.d}/.work/s/orch.jsonl", {"ev": "retry", "task": ONE, "role": "examiner", "id": one["id"], "note": "cut", "stale": True})
        (again,) = self.batch()
        self.assertEqual((self.step_of(again), again["prompt"].split("--block")[1]), (ONE, one["prompt"].split("--block")[1]))

    def test_a_skipped_session_skips_its_entries(self):
        self.to_session()
        self.go("skip", "--step", "exam-s1")
        self.go("next")
        self.assertEqual([e["task"] for e in self.log(ev="skip")][:3], ["exam-s1", ONE, TWO])
        self.assertEqual([e for e in self.log(ev="dispatch", role="examiner") if e["task"] != "exam-s1"], [])

    def test_the_first_look_records_its_class_beside_its_verdict(self):
        pack = self.to_pack()
        row = {"class": "light", "facts": [], "tasks": ["task-1"], "changed_lines": 3, "unproved": []}
        record = {"head": "", "entries": {"L7": {"chars": 9, "files": ["a.py"], "triage": row}}}
        Path(self.d, ".work/s/audits").mkdir(exist_ok=True)
        Path(self.d, ".work/s/audits/exam-packs.json").write_text(json.dumps(record), encoding="utf-8")
        Path(self.d, ".work/s/audits/exam-pack-L7.md").write_text("the pack\n", encoding="utf-8")
        self.answer(pack, "VERDICT: DONE")
        (d,) = self.batch()
        self.assertEqual(sorted(self.looks(d)), [ONE, TWO])  # light is examined in full too
        self.assertIn("audits/exam-pack-L7.md` (9 characters)", d["prompt"])
        self.examine(d, {ONE: [report("partly met", FAULT, word="FIXES")]})
        for x in self.batch():
            self.take(x)
        (event,) = self.log(ev="report", task=ONE)
        self.assertEqual((event["verdict"], event[EXAM_TRIAGE_KEY]), ("FIXES", row))
        self.assertNotIn(EXAM_TRIAGE_KEY, self.log(ev="report", task=TWO)[0])


class PackAgainTest(LooksStage, unittest.TestCase):
    def test_the_packs_are_made_again_only_after_the_branch_moved(self):
        head = {"now": "aaa"}
        fake = mock.patch.object(exam_looks, "branch_head", side_effect=lambda *_: head["now"])  # the stage is no repo
        fake.start()
        self.addCleanup(fake.stop)
        pack = self.to_pack()
        Path(self.d, ".work/s/audits").mkdir(exist_ok=True)
        Path(self.d, ".work/s/audits/exam-packs.json").write_text('{"head": "aaa", "entries": {}}', encoding="utf-8")
        self.answer(pack, "VERDICT: DONE")
        (session,) = self.batch()
        self.examine(session, {}, reached=[ONE])
        head["now"] = "bbb"
        self.assertIn(EXAM_PACK_STEP, [self.step_of(d) for d in self.batch()])
        self.assertEqual(len(self.log(ev="retry", task=EXAM_PACK_STEP)), 1)


class SecondLookTest(FixRoundDrive, unittest.TestCase):
    def test_two_entries_with_findings_share_the_session_of_their_second_looks(self):
        self.plans = {"fix-plan-1": [[("task-2", "L7: rows", "Answers: audit-exam-L7/E1"), ("task-3", "L8: total", "Answers: audit-exam-L8/E1")]]}
        texts: dict[str, str] = {}
        plain = self.examine
        self.examine = lambda d, *args: (texts.update({self.step_of(d): d["prompt"]}), plain(d, *args))[1]
        order, message = self.drive({ONE: [report("partly met", FAULT, word="FIXES")], TWO: [report("partly met", OTHER, word="FIXES")]})
        self.assertEqual([s for s in order if s.startswith("exam-s")], ["exam-s1", "exam-s1-2"], message)
        self.assertTrue({ONE + "-2", TWO + "-2"} <= set(order), order)
        for entry, line, fault in (("L7", L7, FAULT), ("L8", L8, OTHER)):
            part = Path(self.d, f".work/s/audits/exam-part-audit-exam-{entry}-2.md")
            self.assertIn(str(part.name), texts["exam-s1-2"])
            text = part.read_text(encoding="utf-8")
            self.assertIn(line, text)
            self.assertIn(fault["text"], text)


if __name__ == "__main__":
    unittest.main()
