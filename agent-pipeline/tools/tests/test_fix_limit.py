"""A fix task that adds a limit tries it on the data of its finding (fix_limit). The real case: a cap on a snapshot, tested with the cap set low on a small
tree, skipped the very project of the incident."""

import argparse
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import exam_again, fix_limit, plan_check, plan_check_stage, plan_start_gate
from pipeline.fix_cover import cover_clause
from tests.support.tmpdirs import tracked_mkdtemp

ROW = {
    "id": "A2",
    "audit": "audit-arch",
    "severity": "risky",
    "place": "agent-pipeline/tools/pipeline/task_tree.py:60",
    "text": "every ignored file of the job tree (target/, node_modules, venv) is copied to the temp dir with no size bound; a full tmpfs aborts the merge",
}
CAPPED = (
    "C4 (A2): the snapshot is bounded by a new constant in task_tree.py (total bytes and file count); above the cap the task is skipped and its commands get "
    "no task_red key, so a red merge no longer copies every ignored byte of target/ or node_modules into the temp dir (test with the cap monkeypatched low)."
)
TRIED = CAPPED + " C5: a job tree with a node_modules folder of 31000 files still gets its task_red key (test)."
PATHS = ["agent-pipeline/tools/pipeline/task_tree.py", "agent-pipeline/tools/tests/test_task_tree_red.py"]


def fix_task(done, answers="audit-arch/A2"):
    return f"# task-5: cap the snapshot\nOrigin: fix-plan\nAnswers: {answers}\n\nPredicted paths: {', '.join(PATHS)}\nTest: x\nDone: {done}\nturns <= 30\n"


class ProblemsTest(unittest.TestCase):
    def problems(self, done, **row):
        return fix_limit.problems({"task-5": fix_task(done)}, [{**ROW, **row}], {"task-5": PATHS})

    def test_the_real_cap_is_seen_and_names_the_data_of_the_finding(self):
        (line,) = self.problems(CAPPED)
        self.assertTrue(line.startswith("fix-limit: task-5 adds a limit"))
        self.assertIn("node_modules", line)
        self.assertIn("target", line)

    def test_a_criterion_that_tries_it_on_that_data_is_enough(self):
        self.assertEqual(self.problems(TRIED), [])

    def test_a_number_is_a_limit_unless_the_finding_asks_for_it(self):
        done = "C1: the log keeps at most 500 lines (test)."
        self.assertEqual(len(self.problems(done, text="build/out.log grows to 2 GB")), 1)
        self.assertEqual(self.problems(done, text="build/out.log must stay under 500 lines"), [])

    def test_no_limit_or_a_finding_without_data_gives_no_line(self):
        self.assertEqual(self.problems("C1: an unreadable file is skipped (test)."), [])
        self.assertEqual(self.problems(CAPPED, text="the copy has no bound"), [])

    def test_only_the_finding_the_limit_is_for_counts(self):
        other = {**ROW, "id": "E2", "text": "one unreadable file data/locked: no gate_cmd record is written"}
        text = fix_task("C2 (E2): data/locked is skipped (test: data/locked in the job tree). " + CAPPED, "audit-arch/A2, audit-arch/E2")
        (line,) = fix_limit.problems({"task-5": text}, [ROW, other], {"task-5": PATHS})
        self.assertNotIn("locked", line.partition("tries it on")[2])

    def test_a_number_that_only_starts_like_the_one_of_the_finding_is_a_limit(self):
        self.assertEqual(len(self.problems("C1: the log keeps at most 500 lines (test).", text="build/out.log must stay under 50 lines")), 1)

    def test_a_task_that_does_not_answer_the_finding_is_left_alone(self):
        self.assertEqual(fix_limit.problems({"task-5": fix_task(CAPPED, "audit-sec/S1")}, [ROW], {"task-5": PATHS}), [])

    def test_the_planner_is_told(self):
        self.assertIn("tries it on the data of its finding", cover_clause([ROW]))


class RoundTest(unittest.TestCase):
    """Where the line shows: as advice in `cs-plan check` and in the brief of the second look. The start check of the round does not know it."""

    def setUp(self):
        self.stage = Path(tracked_mkdtemp(), ".work", "s")
        self.stage.mkdir(parents=True)
        rows = "- [ ] task-1 a - owner: haiku - review: task\n- [ ] task-5 b - owner: haiku - review: task\n"
        (self.stage / "TASKS.md").write_text(f"## Tasks\n{rows}\n## Graph\nGraph: depends\n", encoding="utf-8")
        (self.stage / "task-1.md").write_text("# task-1: a\nDone: x\n", encoding="utf-8")
        self.events = [{"ev": "dispatch", "id": "a1", "task": "fix-plan-1", "role": "architect", "known": ["task-1"], "findings_asked": [ROW]}]
        (self.stage / "orch.jsonl").write_text(json.dumps(self.events[0]) + "\n", encoding="utf-8")

    def check(self, done):
        (self.stage / "task-5.md").write_text(fix_task(done) + "Entry: L7\n", encoding="utf-8")
        found = plan_check_stage.check_stage(str(self.stage), str(self.stage.parents[1]))[1]
        self.assertEqual([p for p in plan_check.errors_of(found) if "fix-limit" in p], [])
        return [p for p in found if p.startswith("fix-limit:")]

    def brief(self):
        (self.stage / "feedback").mkdir(exist_ok=True)
        (self.stage / "feedback" / "entries.md").write_text("- L7 2026-12-31 [bug] x | done: the red key is set | from: demo\n", encoding="utf-8")
        return exam_again._tasks_part(argparse.Namespace(dir=str(self.stage.parents[1]), stage="s"), "L7", self.events, exam_again.FIRST_ROUND)

    def test_the_real_plan_gets_advice_and_no_start_error(self):
        (line,) = self.check(CAPPED)
        self.assertFalse([p for p in plan_start_gate.fix_round_problems(str(self.stage), self.events, "fix-plan-1") if "limit" in p])
        self.assertIn(f"- seen by a script: {line}", self.brief())

    def test_the_tried_limit_gets_none(self):
        self.assertEqual(self.check(TRIED), [])
        self.assertNotIn("seen by a script", self.brief())


if __name__ == "__main__":
    unittest.main()
