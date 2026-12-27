"""plan_fix.fix_stage_report: a mentions finding grows Predicted paths, two tasks that share a file get a Depends (none when a depends path already orders them), a task over the file cap is left unchanged with a split: line, and a Done: name never grows Predicted paths."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_files, plan_fix

SHARED = "src/mod.py"  # defines compute_total: a task that lists it has a symbol the test file mentions
TEST_FILE = "tests/test_mod.py"  # tracked, mentions compute_total: a task that names it in Goal gets it added
OTHER = "docs/notes.txt"
FILLER = [f"pkg/f{i}.py" for i in range(1, 8)]  # seven files: with SHARED and TEST_FILE, one over TASK_FILES_FAIL


def _git(repo, *args):
    subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True)


def make_repo(root):
    """A git repo in ROOT with SHARED, TEST_FILE and OTHER tracked."""
    Path(root, "src").mkdir()
    Path(root, "docs").mkdir()
    Path(root, "tests").mkdir()
    Path(root, SHARED).write_text("def compute_total():\n    return 1\n", encoding="utf-8")
    Path(root, TEST_FILE).write_text("from src.mod import compute_total\n", encoding="utf-8")
    Path(root, OTHER).write_text("notes\n", encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")


def write_stage(d, tasks):
    """A stage folder D; TASKS is {tid: (predicted list, Done text)}, every task in wave 1 and its Goal names compute_total."""
    bullets = "".join(f"- {tid} change - review: wave W1\n" for tid in tasks)
    Path(d, "TASKS.md").write_text(
        f"# Stage\n\nflags:\n\n## Tasks\n{bullets}\n## Graph\nwave 1: {', '.join(tasks)}\n",
        encoding="utf-8",
    )
    for tid, (predicted, done) in tasks.items():
        Path(d, f"{tid}.md").write_text(
            f"# {tid}: change\nGoal: change `compute_total`\nUI: no\nWave: W1\n"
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

    def test_mentioned_test_file_shared_with_an_earlier_task_gives_the_later_task_a_depends(self):
        write_stage(self.d, {"task-1": ([TEST_FILE], "ok"), "task-2": ([SHARED], "ok")})
        fixed, notes = plan_fix.fix_stage_report(self.d, self.repo)
        self.assertEqual(fixed, ["task-2"])
        self.assertIn(TEST_FILE, predicted_line(self.d, "task-2"))
        ents = {e["id"]: e for e in plan_files.read_entries(self.d)}
        self.assertEqual(ents["task-2"]["depends"], ["task-1"])
        self.assertEqual(ents["task-2"]["wave"], 2)
        self.assertEqual(ents["task-1"]["depends"], [])
        self.assertTrue(any(ln.startswith("depends: task-2 now depends on task-1") for ln in notes))
        self.assertIn("Depends: task-1", Path(self.d, "task-2.md").read_text(encoding="utf-8"))

    def test_added_file_that_no_same_wave_task_shares_gives_no_depends(self):
        write_stage(self.d, {"task-1": ([OTHER], "ok"), "task-2": ([SHARED], "ok")})
        fixed, _ = plan_fix.fix_stage_report(self.d, self.repo)
        self.assertEqual(fixed, ["task-2"])
        ents = {e["id"]: e for e in plan_files.read_entries(self.d)}
        self.assertEqual(ents["task-2"]["depends"], [])
        self.assertEqual(ents["task-2"]["wave"], 1)

    def test_pair_already_ordered_by_a_depends_path_gets_no_new_depends(self):
        write_stage(self.d, {"task-1": ([TEST_FILE], "ok"), "task-2": ([SHARED], "ok")})
        tasks_md = Path(self.d, "TASKS.md")
        tasks_md.write_text(
            tasks_md.read_text(encoding="utf-8").replace("- task-2 change - review: wave W1", "- task-2 change - review: wave W1 - depends: task-1"),
            encoding="utf-8",
        )
        fixed, notes = plan_fix.fix_stage_report(self.d, self.repo)
        self.assertEqual(fixed, ["task-2"])
        self.assertFalse(any(ln.startswith("depends:") for ln in notes))
        ents = {e["id"]: e for e in plan_files.read_entries(self.d)}
        self.assertEqual(ents["task-2"]["depends"], ["task-1"])

    def test_pair_ordered_only_by_a_transitive_depends_chain_gets_no_new_depends(self):
        # task-3 (lists SHARED, which defines compute_total) grows by TEST_FILE, which task-1 lists; task-3 -> task-2 -> task-1 orders the pair, so a direct-only check would add an edge
        write_stage(self.d, {"task-1": ([TEST_FILE], "ok"), "task-2": ([TEST_FILE], "ok"), "task-3": ([SHARED], "ok")})
        tasks_md = Path(self.d, "TASKS.md")
        text = tasks_md.read_text(encoding="utf-8")
        text = text.replace("- task-2 change - review: wave W1", "- task-2 change - review: wave W1 - depends: task-1")
        text = text.replace("- task-3 change - review: wave W1", "- task-3 change - review: wave W1 - depends: task-2")
        tasks_md.write_text(text, encoding="utf-8")
        fixed, notes = plan_fix.fix_stage_report(self.d, self.repo)
        self.assertEqual(fixed, ["task-3"])
        self.assertFalse(any(ln.startswith("depends:") for ln in notes))
        ents = {e["id"]: e for e in plan_files.read_entries(self.d)}
        self.assertEqual(ents["task-3"]["depends"], ["task-2"])

    def test_task_over_the_file_cap_after_the_add_is_left_unchanged_with_a_split_line(self):
        before = ", ".join([*FILLER, SHARED])
        write_stage(self.d, {"task-1": ([TEST_FILE], "ok"), "task-2": ([*FILLER, SHARED], "ok")})
        fixed, notes = plan_fix.fix_stage_report(self.d, self.repo)
        self.assertEqual(fixed, [])
        self.assertEqual(predicted_line(self.d, "task-2"), f"Predicted paths: {before}")
        self.assertTrue(any(ln.startswith("split: task-2") and TEST_FILE in ln for ln in notes))

    def test_url_route_done_name_adds_nothing_to_predicted_paths(self):
        write_stage(self.d, {"task-1": ([TEST_FILE], "GET /api/users returns 200")})
        fixed, notes = plan_fix.fix_stage_report(self.d, self.repo)
        self.assertEqual(fixed, [])
        self.assertEqual(predicted_line(self.d, "task-1"), f"Predicted paths: {TEST_FILE}")
        self.assertFalse(any("/api/users" in ln for ln in notes))

    def test_fix_stage_returns_only_the_fixed_ids(self):
        write_stage(self.d, {"task-1": ([TEST_FILE], "ok"), "task-2": ([SHARED], "ok")})
        self.assertEqual(plan_fix.fix_stage(self.d, self.repo), ["task-2"])


if __name__ == "__main__":
    unittest.main()
