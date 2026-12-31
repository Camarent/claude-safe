"""plan_depends: the `Depends:` line of a task file must name the TASKS.md depends of its entry."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_stage
from pipeline.plan_check import errors_of
from pipeline.plan_check_publish import overlap_problems
from pipeline.plan_depends import depends_line_problems
from tests.support.tmpdirs import tracked_mkdtemp

TASK_2 = "task-2"
TASK_3 = "task-3"
TASK_4 = "task-4"
TASK_5 = "task-5"
TASK_6 = "task-6"
TASK_7 = "task-7"
TASK_8 = "task-8"
TASK_9 = "task-9"


def stage(task_files):
    """A stage dir with task-N.md files (name -> text) -> dir path."""
    d = Path(tracked_mkdtemp())
    for name, text in task_files.items():
        (d / name).write_text(text, encoding="utf-8")
    return str(d)


def ent(tid, depends=()):
    return {"id": tid, "wave": 2, "depends": list(depends)}


class DependsLineProblems(unittest.TestCase):
    def test_missing_line_is_a_problem(self):
        d = stage({f"{TASK_4}.md": f"# {TASK_4}\n\nPredicted paths: a.py\n"})
        got = depends_line_problems(d, [ent(f"{TASK_4}", [f"{TASK_3}"])])
        self.assertEqual(got, [f"{TASK_4}: TASKS.md depends on {TASK_3} but {TASK_4}.md has no Depends line"])

    def test_extra_line_is_a_problem(self):
        d = stage({f"{TASK_4}.md": f"# {TASK_4}\n\nDepends: {TASK_3}\n"})
        got = depends_line_problems(d, [ent(f"{TASK_4}")])
        self.assertEqual(got, [f"{TASK_4}: {TASK_4}.md depends on {TASK_3} but TASKS.md has no depends"])

    def test_different_ids_are_a_problem_naming_both_sets(self):
        d = stage({f"{TASK_4}.md": f"Depends: {TASK_2}\n"})
        got = depends_line_problems(d, [ent(f"{TASK_4}", [f"{TASK_3}"])])
        self.assertEqual(got, [f"{TASK_4}: TASKS.md depends on {TASK_3} but {TASK_4}.md depends on {TASK_2}"])

    def test_equal_sets_in_different_order_are_fine(self):
        d = stage({f"{TASK_5}.md": f"Depends: ops-2, {TASK_3}\n"})
        self.assertEqual(depends_line_problems(d, [ent(f"{TASK_5}", [f"{TASK_3}", "ops-2"])]), [])

    def test_no_depends_on_either_side_is_fine(self):
        d = stage({f"{TASK_6}.md": f"# {TASK_6}\n\nPredicted paths: a.py\n"})
        self.assertEqual(depends_line_problems(d, [ent(f"{TASK_6}")]), [])

    def test_ops_ids_are_compared(self):
        d = stage({f"{TASK_7}.md": "Depends: ops-1\n"})
        self.assertEqual(depends_line_problems(d, [ent(f"{TASK_7}", ["ops-1"])]), [])
        self.assertEqual(
            depends_line_problems(d, [ent(f"{TASK_7}", ["ops-2"])]),
            [f"{TASK_7}: TASKS.md depends on ops-2 but {TASK_7}.md depends on ops-1"],
        )

    def test_line_must_start_the_line(self):
        # a sentence that mentions Depends mid-line is not a Depends line
        d = stage({f"{TASK_8}.md": f"Note: Depends: {TASK_3} is discussed below\n"})
        self.assertEqual(depends_line_problems(d, [ent(f"{TASK_8}")]), [])

    def test_missing_task_file_is_left_to_the_task_file_check(self):
        d = stage({})
        self.assertEqual(depends_line_problems(d, [ent(f"{TASK_9}", [f"{TASK_3}"])]), [])

    def test_wired_into_the_task_file_problems(self):
        # plan_check_stage._task_file_problems reports the mismatch of its entry (the wiring, not only the module)
        d = stage({f"{TASK_4}.md": f"# {TASK_4}\n\nPredicted paths: a.py\n"})
        e = ent(f"{TASK_4}", [f"{TASK_3}"])
        got = plan_check_stage._task_file_problems(d, e, [e], d, [], None, [])
        self.assertIn(f"{TASK_4}: TASKS.md depends on {TASK_3} but {TASK_4}.md has no Depends line", got)


def task_with(predicted, done):
    """A task file text with a Predicted paths line and a Done line; the Test line names no path."""
    return f"Predicted paths: {predicted}\nTest: cs-qrun -- pytest -q\nDone: {done}\n"


def base_repo(rel_paths):
    """A repo dir holding an empty file for each relative path (the files that exist on the base) -> dir path."""
    d = Path(tracked_mkdtemp())
    for rel in rel_paths:
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text("", encoding="utf-8")
    return str(d)


class TestAndDonePathsClosure(unittest.TestCase):
    """A path the Test or Done line of a task names, that another task predicts outside the depends closure."""

    def test_done_path_missing_on_base_and_produced_outside_closure_is_a_problem(self):
        d = stage({f"{TASK_2}.md": task_with("src/base.py", "none"), f"{TASK_3}.md": task_with("a.py", "reads src/base.py")})
        got = depends_line_problems(d, [ent(TASK_3)], [ent(TASK_2), ent(TASK_3)], repo=base_repo([]))
        self.assertEqual(
            got,
            [f"{TASK_3}: reads src/base.py, which {TASK_2} produces, but {TASK_2} is not in {TASK_3}'s depends closure: add it to Depends"],
        )

    def test_done_path_on_a_continuation_line_is_read(self):
        d = stage({f"{TASK_2}.md": task_with("src/base.py", "none"), f"{TASK_3}.md": task_with("a.py", "all hold.\nC1: reads src/base.py")})
        got = depends_line_problems(d, [ent(TASK_3)], [ent(TASK_2), ent(TASK_3)], repo=base_repo([]))
        self.assertEqual(len(got), 1)
        self.assertIn("src/base.py", got[0])

    def test_a_file_both_tasks_write_is_left_to_the_overlap_rule(self):
        d = stage({f"{TASK_2}.md": task_with("src/shared.py", "none"), f"{TASK_3}.md": task_with("src/shared.py", "reads src/shared.py")})
        ents = [ent(TASK_2), ent(TASK_3)]
        self.assertEqual(depends_line_problems(d, [ent(TASK_3)], ents, repo=base_repo(["src/shared.py"])), [])
        self.assertEqual(len(overlap_problems(d, ents)), 1)

    def test_a_pattern_waits_for_the_task_that_makes_its_file_and_not_for_one_that_changes_it(self):
        d = stage({f"{TASK_2}.md": task_with("src/base.py", "none"), f"{TASK_3}.md": "Pattern: src/base.py load\n" + task_with("a.py", "none")})
        ents = [ent(TASK_2), ent(TASK_3)]
        self.assertEqual(len(depends_line_problems(d, [ent(TASK_3)], ents, repo=base_repo([]))), 1)
        self.assertEqual(depends_line_problems(d, [ent(TASK_3)], ents, repo=base_repo(["src/base.py"])), [])

    def test_done_path_only_read_and_existing_on_base_is_not_a_problem(self):
        d = stage({f"{TASK_2}.md": task_with("src/base.py", "none"), f"{TASK_3}.md": task_with("a.py", "reads src/base.py")})
        got = depends_line_problems(d, [ent(TASK_3)], [ent(TASK_2), ent(TASK_3)], repo=base_repo(["src/base.py"]))
        self.assertEqual(got, [])

    def test_done_path_produced_inside_depends_closure_is_not_a_problem(self):
        d = stage(
            {
                f"{TASK_2}.md": task_with("src/base.py", "none"),
                f"{TASK_3}.md": f"Depends: {TASK_2}\n" + task_with("a.py", "reads src/base.py"),
            }
        )
        got = depends_line_problems(d, [ent(TASK_3, [TASK_2])], [ent(TASK_2), ent(TASK_3, [TASK_2])], repo=base_repo([]))
        self.assertEqual(got, [])

    def test_test_path_only_on_test_line_missing_on_base_is_a_problem(self):
        d = stage(
            {f"{TASK_2}.md": task_with("src/base.py", "none"), f"{TASK_3}.md": "Predicted paths: a.py\nTest: cs-qrun -- pytest src/base.py\nDone: none\n"}
        )
        got = depends_line_problems(d, [ent(TASK_3)], [ent(TASK_2), ent(TASK_3)], repo=base_repo([]))
        self.assertEqual(
            got,
            [f"{TASK_3}: reads src/base.py, which {TASK_2} produces, but {TASK_2} is not in {TASK_3}'s depends closure: add it to Depends"],
        )

    def goal_problems(self, on_base):
        d = stage(
            {
                f"{TASK_2}.md": task_with("src/base.py", "none"),
                f"{TASK_3}.md": "Predicted paths: a.py\nGoal: call the reader of\n  src/base.py.\nTest: true\nDone: none\n",
            }
        )
        return depends_line_problems(d, [ent(TASK_3)], [ent(TASK_2), ent(TASK_3)], repo=base_repo(on_base))

    def test_a_new_file_named_only_in_the_goal_is_a_warning(self):
        got = self.goal_problems([])
        self.assertEqual(len(got), 1)
        self.assertIn(f"{TASK_3}: the Goal names src/base.py, which {TASK_2} makes", got[0])
        self.assertEqual(errors_of(got), [])

    def test_a_goal_that_names_a_file_of_the_base_is_not_a_problem(self):
        self.assertEqual(self.goal_problems(["src/base.py"]), [])

    def test_done_path_missing_on_base_produced_by_a_task_depending_on_this_one_is_not_a_problem(self):
        # task-2 reads src/new.py; task-3 depends on task-2 and produces it: a Depends line on task-3 would cycle
        d = stage({f"{TASK_2}.md": task_with("a.py", "reads src/new.py"), f"{TASK_3}.md": f"Depends: {TASK_2}\n" + task_with("src/new.py", "none")})
        got = depends_line_problems(d, [ent(TASK_2)], [ent(TASK_2), ent(TASK_3, [TASK_2])], repo=base_repo([]))
        self.assertEqual(got, [])

    def test_both_predict_and_other_depends_on_this_one_is_not_a_problem(self):
        d = stage(
            {f"{TASK_2}.md": task_with("src/shared.py", "reads src/shared.py"), f"{TASK_3}.md": f"Depends: {TASK_2}\n" + task_with("src/shared.py", "none")}
        )
        got = depends_line_problems(d, [ent(TASK_2)], [ent(TASK_2), ent(TASK_3, [TASK_2])], repo=base_repo(["src/shared.py"]))
        self.assertEqual(got, [])

    def test_task_file_problems_looks_paths_up_in_the_base_repo(self):
        # the repo arg reaches the closure check: src/base.py exists on the base, so reading it gives no finding
        d = stage({f"{TASK_2}.md": task_with("src/base.py", "none"), f"{TASK_3}.md": task_with("a.py", "reads src/base.py")})
        e2, e3 = ent(TASK_2), ent(TASK_3)
        got = plan_check_stage._task_file_problems(d, e3, [e2, e3], base_repo(["src/base.py"]), [], None, [])
        self.assertFalse([m for m in got if "produces, but" in m], got)


if __name__ == "__main__":
    unittest.main()
