"""An entry whose every task the owner skipped is not examined; a skip that accepts finished work keeps its entry."""

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import examiner, examiner_checkout
from pipeline.ctx import Ctx
from pipeline.run import Run
from pipeline.util import read_jsonl
from tests.support.entry_stage import L7, L8

CFG = {"entry_examiner": True, "entry_pairs_examiner": True, "branch_release": "master", "branch_work": "dev", "repo": ""}


class DroppedEntryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git("init", "-q", "-b", "master")
        self.commit(".gitignore", ".work/\npipeline.json\n")
        self.git("checkout", "-q", "-b", "dev")
        (self.root / "pipeline.json").write_text('{"branch_work": "dev"}', encoding="utf-8")
        self.folder = self.root / ".work" / "s"
        (self.folder / "feedback").mkdir(parents=True)
        (self.folder / "feedback" / "entries.md").write_text(f"{L7}\n{L8}\n", encoding="utf-8")
        self.task(1, "L7: keep the rows", "store.py")
        self.task(2, "L8: count", "count.py")

    def git(self, *args):
        name = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "-C", str(self.root), *name, *args], check=True, capture_output=True)

    def commit(self, path, text):
        (self.root / path).write_text(text, encoding="utf-8")
        self.git("add", path)
        self.git("commit", "-q", "-m", path)

    def task(self, n, title, path):
        (self.folder / f"task-{n}.md").write_text(f"# task-{n}: {title}\n\nPredicted paths: {path}\n\nTest: x\nDone: y\n", encoding="utf-8")

    def steps(self, *events):
        (self.folder / "orch.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        return [k for k, _ in examiner.examiner_kinds(argparse.Namespace(dir=str(self.root), stage="s"), CFG)]

    def test_a_skipped_entry_without_work_is_not_examined(self):
        skip = {"ev": "skip", "task": "task-2", "t": 9e12, "note": "dropped"}
        self.assertEqual(self.steps(), ["audit-exam-L7", "audit-exam-L8", "audit-exam-pairs"])
        self.assertEqual(self.steps(skip), ["audit-exam-L7"])

    def test_a_skip_that_accepts_work_keeps_the_entry(self):
        skip = {"ev": "skip", "task": "task-2", "t": 9e12}
        done = {"ev": "report", "task": "task-2", "role": "dev", "verdict": "DONE"}
        self.assertIn("audit-exam-L8", self.steps(done, skip))
        self.commit("count.py", "x\n")  # the lead wrote it by hand
        self.assertIn("audit-exam-L8", self.steps(skip))

    def test_what_an_examiner_leaves_in_the_checkout_is_named(self):
        c = Ctx(Run(stage="s", dir=str(self.root)))
        for agent, files in (("examiner", [["left.txt"]]), ("sec-auditor", [])):
            with self.subTest(agent), contextlib.redirect_stderr(io.StringIO()) as err:
                (self.root / "mine.txt").write_text("x", encoding="utf-8")
                with examiner_checkout.edits_named(c, {"id": "a1", "agent": agent}):
                    (self.root / "left.txt").write_text("x", encoding="utf-8")
                self.assertEqual([e["files"] for e in read_jsonl(c.log)], files)
                self.assertEqual("left.txt" in err.getvalue(), bool(files))
                self.assertNotIn("mine.txt", err.getvalue())
                self.assertTrue((self.root / "left.txt").exists())
                (self.root / "left.txt").unlink()
                Path(c.log).unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
