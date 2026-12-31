"""Chain advice (plan_chain_advice): straight chains of small tasks named as mergeable (synthetic data only)."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check
from pipeline.configuration import TASK_FILES_FAIL, WORK_DIR
from pipeline.plan_chain_advice import MERGE_PREFIX, chain_advice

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
        self.assertEqual(chain_advice(self.d, ents), [])

    def test_plan_with_nothing_to_say_adds_no_line(self):
        ents = [
            self.task(1, "pkg/a.py"),
            self.task(2, "pkg/b.py", depends=[1]),
        ]
        self.assertEqual(chain_advice(self.d, ents), [])


if __name__ == "__main__":
    unittest.main()
