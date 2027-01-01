"""The examiner reads each Done criterion of its entry that a plan-gap round changed, and no round is started for it (plan_criteria). The texts are those of a real round: a reviewer
called two right criteria a contradiction with the code that was there, and the architect rewrote both into the fault of the entry."""

import argparse
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import examiner, feature_review, plan_criteria, plan_run
from pipeline import session as session_mod
from pipeline.backlog_file import parse_line
from pipeline.configuration import PLAN_REVIEW_GAPS_FILE, PLAN_REVIEW_REPORT_FILE, project
from tests.support.tmpdirs import tracked_mkdtemp

ENTRY = (
    "- L430 2026-12-31 [bug] metrics cap_hit compares num_turns (tool results) with the turn cap, so it reports cap hits that did not happen | done: cap_hit "
    "uses the answer count, as the warning does, with a test | src: review-unchecked | from: demo"
)
FIRST = (
    "C1: tools/metrics.py _add_optional sets cap_hit true only when the session's answer count (turn_warning.turns_of over session_totals.transcript_paths of "
    "its sid, the count the warning hook and turn_caps.reached_limit use) is at least turn_cap, or when claude itself reports cap_hit. C2: answers at the cap "
    "gives true; usage cap_hit true with no transcript gives true; no transcript and no cap_hit gives false; when turn_cap is unset, only a claude-reported "
    "cap_hit sets the field. C3: the answer count stands in one function in session_totals.py that both turn_caps.reached_limit and metrics use; "
    "test_turn_caps.py stays green. Mutation check: compare turns with the cap again, the C1 test goes red. Scope: only metrics.py changes."
)
REWRITTEN = (
    "C1: tools/metrics.py _add_optional sets cap_hit true only when the session answer count is above turn_caps.warn_turn(cap) - the same comparison the "
    "warning rule turn_caps.reached_limit makes - or when claude itself reports cap_hit. C2: a session whose answers cannot be counted (no transcript, answer "
    "count 0) with a cap set and no claude-reported cap_hit gives cap_hit true, the same rule as turn_caps.reached_limit; answers above warn_turn(cap) gives "
    "true; usage cap_hit true with no transcript gives true; when turn_cap is unset, only a claude-reported cap_hit sets the field. C3: the answer count "
    "stands in one function in session_totals.py that both turn_caps.reached_limit and metrics use; turn_caps.py reached_limit is rewired to that function "
    "(turn_caps.py is in this task paths) and test_turn_caps.py stays green. Scope: only metrics.py and turn_caps.py change."
)
GAP = "GAP: contradiction: task-4 C2 says no transcript gives false, turn_caps.reached_limit says true"


def entry_of(line):
    """-> the backlog entry of LINE."""
    entry = parse_line(line)
    assert entry is not None
    return entry


def task(done, title="L430 cap_hit uses the answer count"):
    return f"# task-4: {title}\nPredicted paths: tools/metrics.py\n\nTest: x\nDone: {done}\nturns <= 25\n"


def changed(before, after, entry=ENTRY):
    return [c.ref for c in plan_criteria.changes({"task-4": before}, {"task-4": after}, [entry_of(entry)])]


class ChangesTest(unittest.TestCase):
    def test_the_real_round_changed_both_right_criteria_and_not_the_third(self):
        self.assertEqual(set(changed(task(FIRST), task(REWRITTEN))), {"task-4/C1", "task-4/C2"})
        lost = [c.was for c in plan_criteria.changes({"task-4": task(FIRST)}, {"task-4": task(REWRITTEN)}, [entry_of(ENTRY)])]
        self.assertIn("no transcript and no cap_hit gives false", lost)

    def test_more_words_a_new_criterion_and_another_file_name_are_no_change(self):
        old = "C1: the hook of tools/a.py checks the payload of Write before the call. C2: a bad payload is refused."
        for new in (
            "C1: the hook of tools/b.py checks the payload of Write, Edit and NotebookEdit before the call. C2: a bad payload is refused. C3: a log line.",
            "C1: a log line. C2: the hook of tools/a.py checks the payload of Write before the call; a bad payload is refused.",
            old + " Scope: three files.",
        ):
            with self.subTest(new):
                self.assertEqual(changed(task(old), task(new)), [])

    def test_a_negation_a_dropped_and_a_gone_criterion_are_changes(self):
        old = "C1: the run keeps every row. C2: the total is 5 rows. Scope: one file."
        for new, refs in (
            ("C1: the run never keeps every row. C2: the total is 5 rows.", ["task-4/C1"]),
            ("C1: the run keeps every row. C2: the total is 3 rows.", ["task-4/C2"]),
            ("C1: the run keeps every row.", ["task-4/C2"]),
        ):
            with self.subTest(new):
                self.assertEqual(changed(task(old), task(new)), refs)

    def test_a_code_name_counts_when_the_entry_names_it(self):
        entry = "- L430 2026-12-31 [bug] x | done: the field cap_hit is right | from: demo"
        self.assertEqual(changed(task("C1: the field cap_hit is set"), task("C1: the field turn_cap is set"), entry), ["task-4/C1"])
        self.assertEqual(changed(task("C1: the field old_name is set"), task("C1: the field new_name is set"), entry), [])

    def test_a_task_without_an_entry_is_free_and_another_task_may_take_the_criterion(self):
        entries = [entry_of(ENTRY), entry_of(ENTRY.replace("L430", "L431"))]
        other = task("C1: the log is short", "tidy the log")
        self.assertEqual(plan_criteria.changes({"task-4": other}, {"task-4": task("C1: x", "tidy the log")}, entries), [])
        self.assertEqual(plan_criteria.changes({"task-4": task(FIRST)}, {"task-5": task(FIRST)}, entries), [])


class RoundTest(unittest.TestCase):
    """The two routes of a gap round, with a stub architect that writes the real second text."""

    def setUp(self):
        self.d = Path(tracked_mkdtemp())
        self.folder = self.d / ".work" / "f"
        (self.folder / "feedback").mkdir(parents=True)
        (self.folder / "feedback" / "entries.md").write_text(ENTRY + "\n", encoding="utf-8")
        self.task = self.folder / "task-4.md"
        self.prompts: list[str] = []

    def brief(self):
        return examiner.exam_prompt(argparse.Namespace(dir=str(self.d), stage="f"), project(str(self.d)), "audit-exam-L430")

    def plan_run(self, *texts):
        """A plan run whose architect writes FIRST, and the next of TEXTS in each fix round."""
        (self.d / "p").write_text(ENTRY, encoding="utf-8")
        words = iter(("FAIL", "DONE"))

        def architect(_a, _c, _model, prompt, tag):
            if tag == plan_run.PLAN_FIX:
                self.prompts.append(prompt)
                self.task.write_text(task(texts[len(self.prompts) - 1]), encoding="utf-8")
            else:
                self.task.write_text(task(FIRST), encoding="utf-8")
            return "DONE"

        def reviewer(*_args, **_kw):
            word = next(words)
            (self.folder / PLAN_REVIEW_REPORT_FILE).write_text(f"{GAP if word == 'FAIL' else ''}\nVERDICT: {word}\n", encoding="utf-8")
            return {"result": "", "error": False}

        a = argparse.Namespace(dir=str(self.d), feature="f", prompt_file=str(self.d / "p"), dry_run=False, model="sonnet", usage="")
        with (
            mock.patch.object(plan_run, "session", side_effect=architect),
            mock.patch.object(session_mod, "session", side_effect=reviewer),
            mock.patch.object(plan_run, "code_context", return_value=""),
            mock.patch.object(plan_run, "check_now", return_value=(1, [])),
            mock.patch.object(plan_run, "testrun_problems", return_value=[]),
            mock.patch.object(plan_run, "step"),
            mock.patch("builtins.print"),
        ):
            return plan_run.run(a)

    def test_a_changed_criterion_costs_no_round_and_the_examiner_reads_both_texts(self):
        self.assertEqual(self.plan_run(REWRITTEN), 0)
        self.assertEqual(len(self.prompts), 1)
        self.assertIn("A gap may add a criterion", self.prompts[0])
        self.assertIn(REWRITTEN, self.task.read_text(encoding="utf-8"))
        brief = self.brief()
        self.assertRegex(brief, r"`task-4/C2` held: .*no transcript and no cap_hit gives false")
        self.assertIn("it became: a session whose answers cannot be counted", brief)
        self.assertNotIn("`task-4/C3`", brief)

    def test_a_round_that_only_adds_gives_no_fact(self):
        self.plan_run(FIRST + " C4: the log names the count.")
        self.assertNotIn("held:", self.brief())

    def test_the_record_compares_with_the_text_before_the_first_round(self):
        folder, entries = str(self.folder), [entry_of(ENTRY)]
        for texts, kept in (((FIRST, REWRITTEN, REWRITTEN), True), ((FIRST, REWRITTEN, FIRST), False)):
            with self.subTest(kept):
                plan_criteria.clear(folder)
                self.task.write_text(task(texts[0]), encoding="utf-8")
                for text in texts[1:]:
                    before = plan_criteria.snapshot(folder)
                    self.task.write_text(task(text), encoding="utf-8")
                    plan_criteria.note(folder, entries, before)
                self.assertEqual("gives false" in plan_criteria.facts(folder, "L430"), kept)
        self.assertEqual(plan_criteria.facts(folder, "L9"), "")

    def test_a_long_list_ends_with_the_name_of_the_record(self):
        old = " ".join(f"C{n}: the run keeps row {n}." for n in range(1, 15))
        self.task.write_text(task(old), encoding="utf-8")
        before = plan_criteria.snapshot(str(self.folder))
        self.task.write_text(task("C1: nothing"), encoding="utf-8")
        plan_criteria.note(str(self.folder), [entry_of(ENTRY)], before)
        facts = plan_criteria.facts(str(self.folder), "L430")
        self.assertEqual(facts.count(" held: "), 10)
        self.assertIn(f"- 4 more in full: read {self.folder}/criteria-changed.json", facts)

    def test_a_criterion_that_went_with_its_task_is_a_fact(self):
        self.task.write_text(task(FIRST), encoding="utf-8")
        before = plan_criteria.snapshot(str(self.folder))
        self.task.unlink()
        plan_criteria.note(str(self.folder), [entry_of(ENTRY)], before)
        self.assertIn("it became: (gone)", plan_criteria.facts(str(self.folder), "L430"))

    def test_a_phase_plan_gives_the_fact_too(self):
        phase = self.folder / "phases" / "01-a"
        phase.mkdir(parents=True)
        self.task = phase / "task-4.md"
        self.task.write_text(task(FIRST), encoding="utf-8")
        (phase / "TASKS.md").write_text("## Tasks\n- [ ] task-4 L430 a - review: task\n", encoding="utf-8")
        words = iter(("FAIL", "DONE"))

        def session(args, _cwd, _timeout=None, role=None, **_kw):
            if role == plan_run.PLAN_FIX:
                self.prompts.append(json.dumps(args))
                self.task.write_text(task(REWRITTEN), encoding="utf-8")
            else:
                word = next(words)
                (phase / PLAN_REVIEW_REPORT_FILE).write_text(f"{GAP if word == 'FAIL' else ''}\nVERDICT: {word}\n", encoding="utf-8")
            return {"result": "", "error": False}

        a = argparse.Namespace(dir=str(self.d), feature="f", session=session)
        plan = feature_review.PhasePlan("f/phases/01-a", str(phase), "plan it", 1)
        with mock.patch("builtins.print"), mock.patch.object(feature_review.plan_check, "errors_of", return_value=[]):
            self.assertEqual(feature_review.review(a, plan, "task"), [])
        self.assertEqual(len(self.prompts), 1)
        self.assertIn("A gap may add a criterion", self.prompts[0])
        self.assertRegex(self.brief(), r"`task-4/C2` held: .*gives false")
        self.assertFalse((phase / PLAN_REVIEW_GAPS_FILE).exists())


if __name__ == "__main__":
    unittest.main()
