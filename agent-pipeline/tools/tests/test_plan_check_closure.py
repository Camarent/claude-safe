"""Plan check dependency closure: a Needs line naming a route or field must be provided by the task's depends closure or the repo (check_needs, C1); a task that reads a path another task produces must depend on that task, directly or through others (depends_line_problems, C2)."""

import os
import shutil
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_needs
from pipeline.configuration import NEEDS_PREFIX
from pipeline.plan_depends import depends_line_problems
from pipeline.plan_files import bullet, tasks_path
from tests.support.tmpdirs import tracked_mkdtemp

# Task ids as constants: the assertions name the id, not a literal path-like string.
FIRST = "task-1"
SECOND = "task-2"
THIRD = "task-3"


class StageFixture(unittest.TestCase):
    """A stage dir with TASKS.md and one task file per entry, plus a repo dir."""

    def setUp(self):
        self.d = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.repo = os.path.join(self.d, "repo")
        os.makedirs(self.repo)

    def stage(self, tasks):
        """tasks: (id, depends, predicted paths, extra task-file lines) -> TASKS.md and one task file each."""
        with open(tasks_path(self.d), "w") as f:
            for tid, deps, _, _ in tasks:
                f.write(bullet({"id": tid, "title": "t", "wave": 1, "depends": deps}) + "\n")
        for tid, _, predicted, extra in tasks:
            body = f"Depends: {', '.join(self.deps_of(tasks, tid)) or 'nothing'}\nPredicted paths: {', '.join(predicted)}\n" + "".join(extra)
            with open(os.path.join(self.d, tid + ".md"), "w") as f:
                f.write(body)

    @staticmethod
    def deps_of(tasks, tid):
        return next(deps for t, deps, _, _ in tasks if t == tid)

    def ents(self, tasks):
        return [{"id": t, "wave": 1, "depends": deps} for t, deps, _, _ in tasks]


class NeedsRouteFieldTest(StageFixture):
    """C1: a Needs line naming a route or field is satisfied only by a repo file holding it or a depends-closure task creating the file."""

    def test_route_present_in_repo_file_passes(self):
        os.makedirs(os.path.join(self.repo, "src"))
        with open(os.path.join(self.repo, "src", "app.py"), "w") as f:
            f.write('@route("/api/items")\n')
        self.stage([(FIRST, [], [], ["Needs: src/app.py :: /api/items\n"])])
        self.assertEqual(plan_needs.check_needs(self.d, FIRST, self.repo), [])

    def test_route_absent_everywhere_is_flagged(self):
        os.makedirs(os.path.join(self.repo, "src"))
        with open(os.path.join(self.repo, "src", "app.py"), "w") as f:
            f.write('@route("/api/other")\n')
        self.stage([(FIRST, [], [], ["Needs: src/app.py :: /api/items\n"])])
        probs = plan_needs.check_needs(self.d, FIRST, self.repo)
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith(NEEDS_PREFIX))

    def test_field_created_by_task_outside_closure_is_flagged_decoy_in_closure_passes(self):
        self.stage(
            [
                (FIRST, [], ["src/model.py"], []),
                (SECOND, [FIRST], [], ["Needs: src/model.py :: user_email\n"]),
                (THIRD, [], [], ["Needs: src/model.py :: user_email\n"]),
            ]
        )
        self.assertEqual(plan_needs.check_needs(self.d, SECOND, self.repo), [])
        self.assertEqual(len(plan_needs.check_needs(self.d, THIRD, self.repo)), 1)


class ClosureReadsTest(StageFixture):
    """C2: a path an entry reads (Needs path or Pattern path) that another task predicts must come from that task's depends closure."""

    def test_read_path_produced_through_transitive_depends_passes(self):
        self.stage(
            [
                (FIRST, [], ["src/base.py"], []),
                (SECOND, [FIRST], ["src/mid.py"], []),
                (THIRD, [SECOND], [], ["Pattern: src/base.py helper\n"]),
            ]
        )
        self.assertEqual(depends_line_problems(self.d, [self.ents_of(THIRD)], self.ents_list()), [])

    def test_read_path_produced_outside_closure_is_flagged(self):
        self.stage(
            [
                (FIRST, [], ["src/base.py"], []),
                (SECOND, [], [], ["Pattern: src/base.py helper\n"]),
            ]
        )
        probs = depends_line_problems(self.d, [self.ents_of(SECOND)], self.ents_list())
        self.assertEqual(len(probs), 1)
        self.assertIn("src/base.py", probs[0])
        self.assertIn(FIRST, probs[0])

    def test_decoy_depends_passes_and_outside_producer_fails_on_same_stage(self):
        self.stage(
            [
                (FIRST, [], ["src/made.py"], []),
                (SECOND, [FIRST], [], ["Needs: src/made.py :: def main\n"]),
                (THIRD, [], [], ["Needs: src/made.py :: def main\n"]),
            ]
        )
        self.assertEqual(depends_line_problems(self.d, [self.ents_of(SECOND)], self.ents_list()), [])
        self.assertEqual(len(depends_line_problems(self.d, [self.ents_of(THIRD)], self.ents_list())), 1)

    def ents_of(self, tid):
        return next(e for e in self.ents(self._tasks) if e["id"] == tid)

    def ents_list(self):
        return self.ents(self._tasks)

    def stage(self, tasks):
        self._tasks = tasks
        super().stage(tasks)


if __name__ == "__main__":
    unittest.main()
