"""Hub-chain warning (plan_hub_chain): a depends chain linked only by one shared file (synthetic data only)."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check, plan_lint
from pipeline.configuration import WORK_DIR
from pipeline.plan_check_publish import listings, overlap_problems, shared_warnings
from pipeline.plan_files import phase_overlap
from pipeline.plan_hub_chain import HUB_CHAIN_PREFIX, hub_chain_warnings

HUB = "pkg/__init__.py"


class StageCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-hub-chain-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.d = os.path.join(self.root, WORK_DIR, "s")
        os.makedirs(self.d)

    def task(self, n, paths, depends=()):
        with open(os.path.join(self.d, f"task-{n}.md"), "w", encoding="utf-8") as f:
            f.write(f"# T{n}\nPredicted paths: {paths}\n")
        return {"id": f"task-{n}", "wave": n, "depends": [f"task-{x}" for x in depends]}


class HubChainWarningsTest(StageCase):
    def test_five_delete_tasks_chained_by_hub_file_warn_once(self):
        ents = [
            self.task(1, f"pkg/alpha.py, tests/test_alpha.py, {HUB}"),
            self.task(2, f"pkg/beta.py, tests/test_beta.py, {HUB}", depends=[1]),
            self.task(3, f"pkg/gamma.py, tests/test_gamma.py, {HUB}", depends=[2]),
            self.task(4, f"pkg/delta.py, tests/test_delta.py, {HUB}", depends=[3]),
            self.task(5, f"pkg/epsilon.py, tests/test_epsilon.py, {HUB}", depends=[4]),
        ]
        got = hub_chain_warnings(self.d, ents)
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith(HUB_CHAIN_PREFIX))
        for n in range(1, 6):
            self.assertIn(f"task-{n}", got[0])
        self.assertIn(HUB, got[0])
        self.assertEqual(plan_check.errors_of(got), [], "a hub-chain: line never fails a check")

    def test_two_task_chain_not_flagged(self):
        ents = [
            self.task(1, f"pkg/alpha.py, {HUB}"),
            self.task(2, f"pkg/beta.py, {HUB}", depends=[1]),
        ]
        self.assertEqual(hub_chain_warnings(self.d, ents), [])

    def test_pairs_sharing_two_paths_not_flagged(self):
        ents = [
            self.task(1, f"pkg/a.py, pkg/x.py, {HUB}"),
            self.task(2, f"pkg/b.py, pkg/x.py, {HUB}", depends=[1]),
            self.task(3, f"pkg/c.py, pkg/x.py, {HUB}", depends=[2]),
        ]
        self.assertEqual(hub_chain_warnings(self.d, ents), [])


BASELINE = ".ruff-baseline/PLR2004.txt"


class CodelessChainTest(StageCase):
    def chain(self, extra=""):
        return [self.task(n, f"pkg/m{n}.py, {BASELINE}{extra}", depends=[n - 1] if n > 1 else []) for n in range(1, 5)]

    def test_chain_linked_only_by_a_shared_list_file_warns_once(self):
        got = hub_chain_warnings(self.d, self.chain())
        self.assertEqual(len(got), 1)
        self.assertIn("task-1 -> task-2 -> task-3 -> task-4", got[0])
        self.assertEqual(plan_check.errors_of(got), [])

    def test_fan_in_into_one_final_task_is_no_chain(self):
        ents = [self.task(n, f"pkg/m{n}.py, {BASELINE}") for n in range(1, 4)]
        ents.append(self.task(4, "pkg/m4.py", depends=[1, 2, 3]))
        self.assertEqual(hub_chain_warnings(self.d, ents), [])

    def test_chain_whose_task_names_the_dependency_path_is_not_flagged(self):
        ents = self.chain()
        with open(os.path.join(self.d, "task-3.md"), "a", encoding="utf-8") as f:
            f.write("Done: calls the function of pkg/m2.py\n")
        self.assertEqual(hub_chain_warnings(self.d, ents), [])

    def test_absolute_wrapper_path_in_a_test_line_is_no_name(self):
        ents = self.chain()
        with open(os.path.join(self.d, "task-3.md"), "a", encoding="utf-8") as f:
            f.write("Test: python3 -I /synthetic/repo/pkg/qrun.py -- pytest\n")
        self.assertEqual(len(hub_chain_warnings(self.d, self.chain_without_wrapper(ents))), 1)

    def chain_without_wrapper(self, ents):
        with open(os.path.join(self.d, "task-2.md"), "a", encoding="utf-8") as f:
            f.write("Also: pkg/qrun.py\n")
        return ents

    def test_dot_slash_and_absolute_worktree_paths_are_names(self):
        for name in ("./pkg/m2.py", "/synthetic/.wt/s/task-3/pkg/m2.py"):
            with self.subTest(name=name):
                ents = self.chain()
                with open(os.path.join(self.d, "task-3.md"), "a", encoding="utf-8") as f:
                    f.write(f"Done: calls {name}\n")
                self.assertEqual(hub_chain_warnings(self.d, ents), [])

    def test_shared_list_file_is_no_path_conflict(self):
        ents = [self.task(n, f"pkg/m{n}.py, {BASELINE}") for n in range(1, 4)]
        self.assertEqual(overlap_problems(self.d, ents), [])
        self.assertEqual(shared_warnings(self.d, ents), [])
        self.assertEqual(plan_lint.shared_file_errors(listings(self.d, ents)), [])

    def test_a_rewrite_of_the_lists_is_a_conflict(self):
        for extra in (f"Predicted paths: {BASELINE} (mass)\n", f"Predicted paths: {BASELINE}\nTest: scripts/dev.sh ruffwrite\n"):
            with self.subTest(extra=extra):
                ents = [self.task(1, f"pkg/m1.py, {BASELINE}"), {"id": "task-2", "wave": 2, "depends": []}]
                with open(os.path.join(self.d, "task-2.md"), "w", encoding="utf-8") as f:
                    f.write(f"# T2\n{extra}")
                self.assertEqual(len(overlap_problems(self.d, ents)), 1)

    def test_a_forbidden_rewrite_is_no_conflict(self):
        ents = [self.task(n, f"pkg/m{n}.py, {BASELINE}\nDone: edit by hand, never run ruffwrite or a --write mode.") for n in (1, 2)]
        self.assertEqual(overlap_problems(self.d, ents), [])

    def test_phases_sharing_only_list_files_need_no_order(self):
        self.assertIsNone(phase_overlap(["pkg/a.py", BASELINE], ["pkg/b.py", BASELINE]))
        self.assertIsNotNone(phase_overlap([f"{BASELINE} (mass)"], [BASELINE]))
