"""plan_fix.fix_stage: a mentions finding adds the test file, a done-path finding adds a tracked repo file, a decoy path is not added."""

import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_finding_fmt, plan_fix
from tests.support.tmpdirs import tracked_mkdtemp

TASK = "task-1"
PREDICTED = "src/mod.py"
DONE_TRACKED = "docs/notes.txt"
DONE_DECOY = "docs/missing.txt"


def _git(repo, *args):
    subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True)


def make_repo(root):
    """A git repo in ROOT: src/mod.py defines compute_total, tests/test_mod.py mentions it, docs/notes.txt is tracked."""
    Path(root, "src").mkdir()
    Path(root, "tests").mkdir()
    Path(root, "docs").mkdir()
    Path(root, "src", "mod.py").write_text("def compute_total():\n    return 1\n", encoding="utf-8")
    Path(root, "tests", "test_mod.py").write_text("from src.mod import compute_total\n", encoding="utf-8")
    Path(root, DONE_TRACKED).write_text("notes\n", encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")


def write_stage(d, done):
    """A stage folder D with one task: Goal names compute_total, Predicted paths is PREDICTED, Done is DONE."""
    Path(d, "TASKS.md").write_text(
        "# Stage\n\nflags:\n\n## Tasks\n- task-1 change total - review: wave W1\n\n## Graph\nwave 1: task-1\n",
        encoding="utf-8",
    )
    Path(d, f"{TASK}.md").write_text(
        f"Goal: change `compute_total` in {PREDICTED}\nUI: no\nWave: W1\n"
        f"Predicted paths: {PREDICTED}\nTest: cs-qrun -- scripts/dev.sh pytest test_mod.py\n{done}\n",
        encoding="utf-8",
    )


def predicted_line(d):
    """-> the Predicted paths line of task-1 in stage folder D."""
    return next(ln for ln in Path(d, f"{TASK}.md").read_text(encoding="utf-8").splitlines() if ln.startswith("Predicted paths:"))


class FixStageTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        make_repo(self.repo)
        self.d = tracked_mkdtemp()

    def test_mentioned_test_file_is_added_to_predicted_paths(self):
        write_stage(self.d, f"Done: C1 {DONE_TRACKED} is written")
        self.assertEqual(plan_fix.fix_stage(self.d, self.repo), [TASK])
        self.assertIn("tests/test_mod.py", predicted_line(self.d))

    def test_done_path_of_tracked_repo_file_is_added(self):
        write_stage(self.d, f"Done: C1 {DONE_TRACKED} is written")
        plan_fix.fix_stage(self.d, self.repo)
        self.assertIn(DONE_TRACKED, predicted_line(self.d))

    def test_decoy_done_path_not_in_repo_is_not_added(self):
        write_stage(self.d, f"Done: C1 {DONE_DECOY} is written")
        plan_fix.fix_stage(self.d, self.repo)
        self.assertNotIn(DONE_DECOY, predicted_line(self.d))

    def test_second_run_changes_nothing(self):
        write_stage(self.d, f"Done: C1 {DONE_TRACKED} is written")
        plan_fix.fix_stage(self.d, self.repo)
        before = predicted_line(self.d)
        self.assertEqual(plan_fix.fix_stage(self.d, self.repo), [])
        self.assertEqual(predicted_line(self.d), before)


class FindingFormatTest(unittest.TestCase):
    def test_mentions_msg_round_trips_through_its_regex(self):
        msg = plan_finding_fmt.mentions_msg("task-7", "tests/test_mod.py", "compute_total")
        m = plan_finding_fmt.MENTIONS_RE.match(msg)
        assert m is not None  # a test narrows the match: the builder must match its own regex
        self.assertEqual((m[1], m[2]), ("task-7", "tests/test_mod.py"))

    def test_done_path_msg_round_trips_through_its_regex(self):
        msg = plan_finding_fmt.done_path_msg("task-7", "docs/notes.txt")
        m = plan_finding_fmt.DONE_PATH_RE.match(msg)
        assert m is not None  # a test narrows the match: the builder must match its own regex
        self.assertEqual((m[1], m[2]), ("task-7", "docs/notes.txt"))
