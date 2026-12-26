"""plan check of a synthetic stage has no docs-impact or docs-shared problem: two tasks cite one doc, and same-wave tasks write one doc."""

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_stage

DOC = "docs/m.md"


class CheckIsDocsFree(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-project-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)
        with open(os.path.join(self.root, "pipeline.json"), "w", encoding="utf-8") as f:
            json.dump({"docs_dir": "docs"}, f)
        os.makedirs(os.path.join(self.root, "docs"))
        with open(os.path.join(self.root, DOC), "w", encoding="utf-8") as f:
            f.write("see src/a.py for the parser\n")  # the doc cites a code path the task changes

    def write(self, name, text):
        with open(os.path.join(self.d, name), "w", encoding="utf-8") as f:
            f.write(text)

    def check(self, task1_paths, task2_paths):
        self.write(
            "TASKS.md",
            "## Tasks\n- [ ] task-1 one - owner: haiku - review: wave W1, haiku\n- [ ] task-2 two - owner: haiku - review: wave W1, haiku\n",
        )
        self.write("task-1.md", f"# task-1 one\nWave: W1\nPredicted paths: {task1_paths}\nGoal: keep {DOC} in step\nTest: t\n")
        self.write("task-2.md", f"# task-2 two\nWave: W1\nPredicted paths: {task2_paths}\nGoal: keep {DOC} in step\nTest: t\n")
        return plan_check_stage.check_stage(self.d, repo=self.root)[1]

    def test_tasks_citing_one_doc_give_no_docs_impact(self):
        probs = self.check("src/a.py", "src/b.py")
        self.assertEqual([p for p in probs if "docs-impact" in p], [])

    def test_same_wave_tasks_writing_one_doc_give_no_shared_line(self):
        probs = self.check(f"src/a.py, {DOC}", f"src/b.py, {DOC}")
        self.assertEqual([p for p in probs if "docs-shared" in p], [])


if __name__ == "__main__":
    unittest.main()
