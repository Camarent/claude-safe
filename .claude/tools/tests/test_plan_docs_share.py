"""Same-wave tasks never cite one docs file (synthetic task files only): plan_docs_share.shared_docs_problems flags a docs file named in a Done or Test step, which the Predicted-paths rule misses."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import WORK_DIR
from pipeline.plan_check import errors_of
from pipeline.plan_docs_share import shared_docs_problems


class SharedDocsTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-docsshare-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.d = os.path.join(self.root, WORK_DIR, "s")
        os.makedirs(self.d)

    def task(self, n, body, wave):
        with open(os.path.join(self.d, f"task-{n}.md"), "w", encoding="utf-8") as f:
            f.write(f"# T{n}\n{body}\n")
        return {"id": f"task-{n}", "wave": wave, "depends": []}

    def test_docs_file_cited_in_done_by_two_same_wave_tasks_is_a_problem(self):
        ents = [
            self.task(1, "Predicted paths: src/a.py\nDone: docs/modules/crates.md gains a row", 1),
            self.task(2, "Predicted paths: src/b.py\nDone: check docs/modules/crates.md", 1),
        ]
        probs = shared_docs_problems(self.d, ents)
        self.assertEqual(len(probs), 1, probs)
        self.assertTrue(probs[0].startswith("docs-shared: task-1 and task-2 both cite docs/modules/crates.md"), probs)
        self.assertEqual(errors_of(probs), probs)

    def test_docs_file_cited_in_test_step_is_a_problem(self):
        ents = [
            self.task(1, "Predicted paths: src/a.py\nTest: grep -q x docs/ARCH.md", 1),
            self.task(2, "Predicted paths: src/b.py\nTest: grep -q y docs/ARCH.md.", 1),
        ]
        probs = shared_docs_problems(self.d, ents)
        self.assertEqual(len(probs), 1, probs)
        self.assertIn("docs/ARCH.md", probs[0])

    def test_same_docs_file_in_different_waves_is_not_a_problem(self):
        ents = [
            self.task(1, "Predicted paths: src/a.py\nDone: docs/modules/crates.md", 1),
            self.task(2, "Predicted paths: src/b.py\nDone: docs/modules/crates.md", 2),
        ]
        self.assertEqual(shared_docs_problems(self.d, ents), [])

    def test_one_later_docs_task_alone_is_not_a_problem(self):
        ents = [
            self.task(1, "Predicted paths: src/a.py\nDone: code only", 1),
            self.task(2, "Predicted paths: docs/modules/crates.md\nDone: docs/modules/crates.md updated", 1),
        ]
        self.assertEqual(shared_docs_problems(self.d, ents), [])

    def test_docs_file_named_only_on_do_not_touch_line_is_not_a_problem(self):
        ents = [
            self.task(1, "Predicted paths: src/a.py\nDo not touch: docs/modules/crates.md", 1),
            self.task(2, "Predicted paths: src/b.py\nDone: docs/modules/crates.md is read-only here", 1),
        ]
        self.assertEqual(shared_docs_problems(self.d, ents), [])

    def test_bare_root_md_name_cited_by_two_tasks_is_a_problem(self):
        ents = [
            self.task(1, "Predicted paths: src/a.py\nDone: README.md gains a row", 1),
            self.task(2, "Predicted paths: src/b.py\nDone: README.md gains a row", 1),
        ]
        probs = shared_docs_problems(self.d, ents)
        self.assertEqual(len(probs), 1, probs)
        self.assertIn("README.md", probs[0])

    def test_read_only_context_files_are_exempt(self):
        ents = [
            self.task(1, "Predicted paths: src/a.py\nGoal: read CLAUDE.md and .notes/run.md", 1),
            self.task(2, "Predicted paths: src/b.py\nGoal: read CLAUDE.md and .notes/run.md", 1),
        ]
        self.assertEqual(shared_docs_problems(self.d, ents), [])
