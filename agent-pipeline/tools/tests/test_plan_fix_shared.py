"""plan_fix.fix_stage_report: a Done: name grows Predicted paths, two same-wave tasks that share a file get a Depends, a task over the file cap is left unchanged with a split: line, and a Done: name that is no tracked file gets a hint."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_files, plan_fix

SHARED = "src/mod.py"
OTHER = "docs/notes.txt"
FILLER = [f"pkg/f{i}.py" for i in range(1, 9)]  # eight files: one more makes nine, over TASK_FILES_FAIL


def _git(repo, *args):
    subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True)


def make_repo(root):
    """A git repo in ROOT with SHARED and OTHER tracked."""
    Path(root, "src").mkdir()
    Path(root, "docs").mkdir()
    Path(root, SHARED).write_text("def compute_total():\n    return 1\n", encoding="utf-8")
    Path(root, OTHER).write_text("notes\n", encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")


def write_stage(d, tasks):
    """A stage folder D; TASKS is {tid: (predicted list, Done text)}, every task in wave 1."""
    bullets = "".join(f"- {tid} change - review: wave W1\n" for tid in tasks)
    Path(d, "TASKS.md").write_text(
        f"# Stage\n\nflags:\n\n## Tasks\n{bullets}\n## Graph\nwave 1: {', '.join(tasks)}\n",
        encoding="utf-8",
    )
    for tid, (predicted, done) in tasks.items():
        Path(d, f"{tid}.md").write_text(
            f"# {tid}: change\nGoal: change the task\nUI: no\nWave: W1\n"
            f"Predicted paths: {', '.join(predicted)}\nTest: cs-qrun -- scripts/dev.sh pytest test_mod.py\nDone: {done}\n",
            encoding="utf-8",
        )


def predicted_line(d, tid):
    """-> the Predicted paths line of task TID in stage folder D."""
    return next(ln for ln in Path(d, f"{tid}.md").read_text(encoding="utf-8").splitlines() if ln.startswith("Predicted paths:"))


class FixSharedTest(unittest.TestCase):
    def setUp(self):
        repo = tempfile.TemporaryDirectory()
        self.addCleanup(repo.cleanup)
        self.repo = repo.name
        make_repo(self.repo)
        stage = tempfile.TemporaryDirectory()
        self.addCleanup(stage.cleanup)
        self.d = stage.name

    def test_done_name_that_shares_a_file_gives_the_later_task_a_depends(self):
        write_stage(self.d, {"task-1": ([SHARED], "ok"), "task-2": (["docs/other.md"], f"touches {SHARED}")})
        fixed, notes = plan_fix.fix_stage_report(self.d, self.repo)
        self.assertEqual(fixed, ["task-2"])
        self.assertIn(SHARED, predicted_line(self.d, "task-2"))
        ents = {e["id"]: e for e in plan_files.read_entries(self.d)}
        self.assertEqual(ents["task-2"]["depends"], ["task-1"])
        self.assertEqual(ents["task-2"]["wave"], 2)
        self.assertEqual(ents["task-1"]["depends"], [])
        self.assertTrue(any(ln.startswith("depends: task-2 now depends on task-1") for ln in notes))
        self.assertIn("Depends: task-1", Path(self.d, "task-2.md").read_text(encoding="utf-8"))

    def test_added_file_that_no_same_wave_task_shares_gives_no_depends(self):
        write_stage(self.d, {"task-1": ([SHARED], "ok"), "task-2": (["docs/other.md"], f"touches {OTHER}")})
        fixed, _ = plan_fix.fix_stage_report(self.d, self.repo)
        self.assertEqual(fixed, ["task-2"])
        ents = {e["id"]: e for e in plan_files.read_entries(self.d)}
        self.assertEqual(ents["task-2"]["depends"], [])
        self.assertEqual(ents["task-2"]["wave"], 1)

    def test_task_over_the_file_cap_after_the_add_is_left_unchanged_with_a_split_line(self):
        before = ", ".join(FILLER)
        write_stage(self.d, {"task-1": ([SHARED], "ok"), "task-2": (FILLER, f"touches {SHARED}")})
        fixed, notes = plan_fix.fix_stage_report(self.d, self.repo)
        self.assertEqual(fixed, [])
        self.assertEqual(predicted_line(self.d, "task-2"), f"Predicted paths: {before}")
        self.assertTrue(any(ln.startswith("split: task-2") and SHARED in ln for ln in notes))

    def test_url_route_done_name_is_not_added_and_gets_a_hint(self):
        write_stage(self.d, {"task-1": ([SHARED], "GET /api/users returns 200")})
        fixed, notes = plan_fix.fix_stage_report(self.d, self.repo)
        self.assertEqual(fixed, [])
        self.assertEqual(predicted_line(self.d, "task-1"), f"Predicted paths: {SHARED}")
        self.assertTrue(any(ln.startswith("hint: task-1") and "/api/users" in ln for ln in notes))

    def test_bare_directory_done_name_is_not_added_and_gets_a_hint(self):
        write_stage(self.d, {"task-1": ([SHARED], "docs/ holds the notes")})
        fixed, notes = plan_fix.fix_stage_report(self.d, self.repo)
        self.assertEqual(fixed, [])
        self.assertEqual(predicted_line(self.d, "task-1"), f"Predicted paths: {SHARED}")
        self.assertTrue(any(ln.startswith("hint: task-1") and "docs/" in ln for ln in notes))

    def test_fix_stage_returns_only_the_fixed_ids(self):
        write_stage(self.d, {"task-1": ([SHARED], "ok"), "task-2": (["docs/other.md"], f"touches {SHARED}")})
        self.assertEqual(plan_fix.fix_stage(self.d, self.repo), ["task-2"])


if __name__ == "__main__":
    unittest.main()
