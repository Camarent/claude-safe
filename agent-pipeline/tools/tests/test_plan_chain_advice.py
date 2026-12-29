"""Chain advice (plan_chain_advice): straight chains of small tasks named as mergeable, and depends links that share only docs or tests (synthetic data only)."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check
from pipeline.configuration import TASK_FILES_FAIL, WORK_DIR
from pipeline.plan_chain_advice import DOCS_PREFIX, MERGE_PREFIX, chain_advice, longest_chain

CODE = "pkg/shared.py"
DOC = "docs/shared.md"
TEST = "tests/test_shared.py"


class ChainAdviceTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-chain-advice-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.d = os.path.join(self.root, WORK_DIR, "s")
        os.makedirs(self.d)

    def task(self, n, paths, depends=(), text=""):
        with open(os.path.join(self.d, f"task-{n}.md"), "w", encoding="utf-8") as f:
            f.write(f"# T{n}\nPredicted paths: {paths}\n{text}\n")
        return {"id": f"task-{n}", "depends": [f"task-{x}" for x in depends]}

    def test_straight_chain_of_small_tasks_sharing_code_is_one_merge(self):
        ents = [
            self.task(1, f"pkg/a.py, {CODE}"),
            self.task(2, f"pkg/b.py, {CODE}", depends=[1]),
            self.task(3, f"pkg/c.py, {CODE}", depends=[2]),
        ]
        got = chain_advice(self.d, ents)
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith(MERGE_PREFIX))
        for n in range(1, 4):
            self.assertIn(f"task-{n}", got[0])
        self.assertEqual(plan_check.errors_of(got), [], "a chain-merge: line never fails a check")

    def test_merge_stops_when_merged_files_exceed_task_limit(self):
        n = TASK_FILES_FAIL  # n chained tasks of two files each, neighbours sharing one: n + 1 files merged
        ents = [self.task(i, f"pkg/f{i}.py, pkg/f{i + 1}.py", depends=[i - 1] if i > 1 else []) for i in range(1, n + 1)]
        self.assertEqual([x for x in chain_advice(self.d, ents) if x.startswith(MERGE_PREFIX)], [])

    def test_task_over_small_size_breaks_the_merge(self):
        ents = [
            self.task(1, f"pkg/a.py, {CODE}"),
            self.task(2, f"pkg/b.py, pkg/c.py, pkg/d.py, {CODE}", depends=[1]),
        ]
        self.assertEqual([x for x in chain_advice(self.d, ents) if x.startswith(MERGE_PREFIX)], [])

    def test_fan_in_task_is_not_a_straight_chain(self):
        ents = [
            self.task(1, f"pkg/a.py, {CODE}"),
            self.task(2, f"pkg/b.py, {CODE}"),
            self.task(3, f"pkg/c.py, {CODE}", depends=[1, 2]),
        ]
        self.assertEqual([x for x in chain_advice(self.d, ents) if x.startswith(MERGE_PREFIX)], [])

    def test_link_sharing_only_a_test_file_is_not_a_code_merge(self):
        ents = [
            self.task(1, f"pkg/a.py, {TEST}"),
            self.task(2, f"pkg/b.py, {TEST}", depends=[1]),
        ]
        got = chain_advice(self.d, ents)
        self.assertEqual([x for x in got if x.startswith(MERGE_PREFIX)], [])
        self.assertEqual(len([x for x in got if x.startswith(DOCS_PREFIX)]), 1)

    def test_link_sharing_only_docs_is_named_with_the_files(self):
        ents = [
            self.task(1, f"pkg/a.py, {DOC}"),
            self.task(2, f"pkg/b.py, {DOC}", depends=[1]),
        ]
        got = chain_advice(self.d, ents)
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith(DOCS_PREFIX))
        self.assertIn(DOC, got[0])
        self.assertIn("task-1", got[0])
        self.assertIn("task-2", got[0])

    def test_link_sharing_a_code_file_is_not_named_as_docs_only(self):
        ents = [
            self.task(1, f"pkg/a.py, {CODE}, {DOC}"),
            self.task(2, f"pkg/b.py, {CODE}, {DOC}", depends=[1]),
        ]
        self.assertEqual([x for x in chain_advice(self.d, ents) if x.startswith(DOCS_PREFIX)], [])

    def test_link_whose_dependent_names_a_code_path_of_the_dependency_is_not_named(self):
        ents = [
            self.task(1, f"pkg/a.py, {DOC}"),
            self.task(2, f"pkg/b.py, {DOC}", depends=[1], text="Reads pkg/a.py at run time."),
        ]
        self.assertEqual([x for x in chain_advice(self.d, ents) if x.startswith(DOCS_PREFIX)], [])

    def test_plan_with_nothing_to_say_adds_no_line(self):
        ents = [
            self.task(1, "pkg/a.py"),
            self.task(2, "pkg/b.py", depends=[1]),
        ]
        self.assertEqual(chain_advice(self.d, ents), [])

    def test_longest_chain_counts_merged_chain_once_and_drops_links(self):
        ents = [
            self.task(1, f"pkg/a.py, {CODE}"),
            self.task(2, f"pkg/b.py, {CODE}", depends=[1]),
            self.task(3, f"pkg/c.py, {CODE}", depends=[2]),
            self.task(4, f"pkg/d.py, {DOC}", depends=[3]),
            self.task(5, f"pkg/e.py, {DOC}", depends=[4]),
        ]
        self.assertEqual(longest_chain(ents), 5)
        self.assertEqual(longest_chain(ents, merges=[["task-1", "task-2", "task-3"]]), 3)
        self.assertEqual(longest_chain(ents, dropped={("task-3", "task-4")}), 3)


if __name__ == "__main__":
    unittest.main()
