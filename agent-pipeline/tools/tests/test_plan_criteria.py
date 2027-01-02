"""The Done criteria of an entry over the plan-gap rounds: a script puts back what a round changed (plan_freeze), and the examiner reads both texts
(plan_criteria). The texts are those of a real round: a reviewer called two right criteria a contradiction with the code that was there, and the architect
rewrote both into the fault of the entry."""

import argparse
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import feature_review, plan_criteria, plan_freeze, plan_run
from pipeline import session as session_mod
from pipeline.backlog_file import parse_line
from pipeline.configuration import PLAN_REVIEW_GAPS_FILE, PLAN_REVIEW_REPORT_FILE, project
from tests.support.criteria_texts import ENTRY, FIRST, REWRITTEN, task
from tests.support.exam_brief import first_brief
from tests.support.tmpdirs import tracked_mkdtemp

GAP = "GAP: contradiction: task-4 C2 says no transcript gives false, turn_caps.reached_limit says true"


def entry_of(line):
    """-> the backlog entry of LINE."""
    entry = parse_line(line)
    assert entry is not None
    return entry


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
        return first_brief(argparse.Namespace(dir=str(self.d), stage="f"), project(str(self.d)), "audit-exam-L430")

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

    def test_the_real_round_cannot_rewrite_a_criterion_and_costs_no_second_round(self):
        self.assertEqual(self.plan_run(REWRITTEN), 0)
        self.assertEqual(len(self.prompts), 1)
        self.assertIn("A gap may add a criterion", self.prompts[0])
        text = self.task.read_text(encoding="utf-8")
        self.assertIn("is at least turn_cap", text)
        self.assertIn("no transcript and no cap_hit gives false", text)
        self.assertNotIn("whose answers cannot be counted", text)
        brief = self.brief()
        self.assertRegex(brief, r"`task-4/C2` holds: .*no transcript and no cap_hit gives false")
        self.assertIn("the round wrote: a session whose answers cannot be counted", brief)
        self.assertNotIn("`task-4/C3`", brief)

    def test_a_round_that_only_adds_gives_no_fact(self):
        self.plan_run(FIRST + " C4: the log names the count.")
        self.assertIn("C4: the log names the count.", self.task.read_text(encoding="utf-8"))
        self.assertNotIn("holds:", self.brief())

    def round(self, change):
        """One fix round over the plan that calls CHANGE. -> what it printed."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), plan_freeze.gap_round(str(self.folder)):
            change()
        return out.getvalue()

    def rewrite(self, text, name="task-4"):
        (self.folder / f"{name}.md").write_text(text, encoding="utf-8")

    def test_the_fact_of_a_round_outlives_the_next_round(self):
        folder = str(self.folder)
        self.rewrite(task(FIRST))
        self.assertEqual(self.round(lambda: None), "")
        self.assertFalse((self.folder / "criteria-changed.json").exists())
        self.assertEqual(self.round(lambda: self.rewrite(task(REWRITTEN))).count("criteria-kept:"), 2)
        self.assertEqual(self.round(lambda: self.rewrite(task(FIRST.partition(" C3:")[0]))).count("task-4/C3"), 1)  # another criterion
        self.assertIn("`task-4/C3` holds:", plan_criteria.facts(folder, "L430"))
        self.assertIn("gives false", plan_criteria.facts(folder, "L430"))
        self.assertEqual(plan_criteria.facts(folder, "L9"), "")
        plan_criteria.clear(folder)
        self.assertEqual(plan_criteria.facts(folder, "L430"), "")

    def test_a_done_text_without_labels_comes_back(self):
        self.rewrite(task("the run keeps every row."))
        self.round(lambda: self.rewrite(task("the run keeps no row. C1: a log line.")))
        self.assertIn("\nDone: the run keeps every row. C1: a log line.\n", self.task.read_text(encoding="utf-8"))

    def test_only_the_changed_criterion_comes_back(self):
        self.rewrite(task("C1: the run keeps every row. C2: the total is 5."))
        told = self.round(lambda: self.rewrite(task("C1: the run keeps no row. C2: the total is 5 and the log names it. C3: a log line.")))
        self.assertIn("\nDone: C1: the run keeps every row. C2: the total is 5 and the log names it. C3: a log line.\n", self.task.read_text(encoding="utf-8"))
        self.assertIn("criteria-kept: task-4/C1", told)
        self.assertNotIn("C2", told)

    def test_a_criterion_comes_back_to_the_new_number_of_its_task(self):
        self.rewrite(task("C1: the run keeps every row."))

        def insert():
            self.rewrite(task("C1: the run keeps no row.").replace("# task-4", "# task-5"), "task-5")
            self.rewrite("# task-4: first a list\nTest: x\nDone: C1: a list.\n")

        self.round(insert)
        self.assertIn("Done: C1: the run keeps every row.", (self.folder / "task-5.md").read_text(encoding="utf-8"))
        self.assertIn("Done: C1: a list.", self.task.read_text(encoding="utf-8"))

    def split(self, *parts):
        """A round that takes task-4 away and writes a task of the same entry for each of PARTS. -> what it printed."""
        self.rewrite(task("C1: the run keeps every row. C2: the total is 5."))

        def change():
            self.task.unlink()
            for n, text in enumerate(parts, 5):
                self.rewrite(f"# task-{n}: L430 part {n}\nTest: x\nDone: {text}\n", f"task-{n}")

        return self.round(change)

    def test_a_split_task_does_not_come_back_beside_its_parts(self):
        told = self.split("C1: the run keeps every row.", "C1: the total is 5 or more, but never 7.")
        self.assertFalse(self.task.exists())
        self.assertRegex(told, r"^criteria-kept: task-4/C2: moved: .*\n$")
        self.assertIn("`task-4/C2` holds: the total is 5", plan_criteria.facts(str(self.folder), "L430"))

    def test_a_split_that_keeps_no_criterion_brings_the_task_back(self):
        told = self.split("C1: the run keeps no row.", "C1: the total is 6.")
        self.assertIn("C1: the run keeps every row. C2: the total is 5.", self.task.read_text(encoding="utf-8"))
        self.assertNotIn("moved", told)
        self.assertEqual(told.count("the old text is back"), 2)

    def test_a_task_of_another_entry_does_not_count_as_a_part(self):
        (self.folder / "feedback" / "entries.md").write_text(f"{ENTRY}\n{ENTRY.replace('L430', 'L431')}\n", encoding="utf-8")
        self.rewrite(task("C1: the run keeps every row."))

        def change():
            self.task.unlink()
            self.rewrite("# task-5: L431 other\nTest: x\nDone: C1: the run keeps every row.\n", "task-5")

        self.assertNotIn("moved", self.round(change))
        self.assertTrue(self.task.exists())

    def test_a_removed_task_of_an_entry_comes_back_with_its_row(self):
        row = "- task-4 L430 a - review: task\n"
        tasks = self.folder / "TASKS.md"
        tasks.write_text(f"# f\nGraph: depends\n\n## Tasks\n{row}\n## Graph\n", encoding="utf-8")
        self.rewrite(task(FIRST))

        def remove():
            self.task.unlink()
            tasks.write_text(tasks.read_text(encoding="utf-8").replace(row, ""), encoding="utf-8")

        self.round(remove)
        self.assertEqual(self.task.read_text(encoding="utf-8"), task(FIRST))
        self.assertIn(row, tasks.read_text(encoding="utf-8"))
        self.assertIn("the round wrote: (gone)", plan_criteria.facts(str(self.folder), "L430"))

    def test_a_long_list_ends_with_the_name_of_the_record(self):
        old = " ".join(f"C{n}: the run keeps row {n}." for n in range(1, 15))
        self.task.write_text(task(old), encoding="utf-8")
        self.round(lambda: self.rewrite(task("C1: nothing")))
        facts = plan_criteria.facts(str(self.folder), "L430")
        self.assertEqual(facts.count(" holds: "), 10)
        self.assertIn(f"- 4 more in full: read {self.folder}/criteria-changed.json", facts)

    def test_a_phase_plan_is_frozen_too(self):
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
        self.assertIn("no transcript and no cap_hit gives false", self.task.read_text(encoding="utf-8"))
        self.assertRegex(self.brief(), r"`task-4/C2` holds: .*gives false")
        self.assertFalse((phase / PLAN_REVIEW_GAPS_FILE).exists())


if __name__ == "__main__":
    unittest.main()
