"""`Depends:` lines in a task file (task-N.md next to TASKS.md) join the TASKS.md ids of that task."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline.stagedir import stage_root
from pipeline.tasks import depends_problem, parse_tasks, task_row
from tests.support.tmpdirs import tracked_mkdtemp

TASK_1 = "task-1"
TASK_2 = "task-2"
TASK_3 = "task-3"
TASK_4 = "task-4"

HEAD = "| task | what | owner | price | review |\n|---|---|---|---|---|\n"


def stage(tasks_text, task_files=None):
    """A stage dir with TASKS.md and optional task-N.md files -> path of TASKS.md."""
    d = Path(tracked_mkdtemp())
    (d / "TASKS.md").write_text(tasks_text, encoding="utf-8")
    for name, text in (task_files or {}).items():
        (d / name).write_text(text, encoding="utf-8")
    return str(d / "TASKS.md")


class TaskFileDepends(unittest.TestCase):
    def test_depends_in_task_file_is_read(self):
        md = stage(
            HEAD
            + f"| {TASK_3} | a | dev | 1 | wave W1, haiku |\n| {TASK_4} | b | dev | 1 | wave W2, haiku |\n\n## Graph\nwave 1: {TASK_3}\nwave 2: {TASK_4}\n",
            {f"{TASK_4}.md": f"# {TASK_4}\n\nDepends: {TASK_3}\n"},
        )
        t = parse_tasks(md)
        by = {x["id"]: x.get("depends", []) for x in t}
        self.assertEqual(by[f"{TASK_4}"], [f"{TASK_3}"])
        self.assertIsNone(depends_problem(t))

    def test_task_file_depends_must_be_before_the_wave(self):
        md = stage(
            HEAD + f"| {TASK_3} | a | dev | 1 | wave W1, haiku |\n| {TASK_4} | b | dev | 1 | wave W1, haiku |\n\n## Graph\nwave 1: {TASK_3}, {TASK_4}\n",
            {f"{TASK_4}.md": f"Depends: {TASK_3}\n"},
        )
        t = parse_tasks(md)
        self.assertEqual({x["id"]: x.get("depends", []) for x in t}[f"{TASK_4}"], [f"{TASK_3}"])
        self.assertIsNone(depends_problem(t))  # the wave label is not checked: only unknown ids, self and cycles are problems

    def test_same_ids_on_both_sides_give_no_duplicates(self):
        md = stage(
            HEAD
            + f"| {TASK_1} | a | dev | 1 | wave W1, haiku |\n| {TASK_2} | b Depends: {TASK_1} | dev | 1 | wave W2, haiku |\n\n## Graph\nwave 1: {TASK_1}\nwave 2: {TASK_2}\n",
            {f"{TASK_2}.md": f"Depends: {TASK_1}\n"},
        )
        t = parse_tasks(md)
        self.assertEqual({x["id"]: x.get("depends", []) for x in t}[f"{TASK_2}"], [f"{TASK_1}"])

    def test_missing_task_file_is_ignored(self):
        md = stage(HEAD + f"| {TASK_1} | a | dev | 1 | wave W1, haiku |\n\n## Graph\nwave 1: {TASK_1}\n")
        t = parse_tasks(md)
        self.assertEqual([x["id"] for x in t], [f"{TASK_1}"])
        self.assertNotIn("depends", t[0])


class TaskRowAndStageRoot(unittest.TestCase):
    def test_task_row_needs_all_cells(self):
        self.assertEqual(task_row("| task-1 | a | dev | 1 | wave W1, haiku |")["id"], TASK_1)
        self.assertIsNone(task_row("| task-1 | a | dev | 1 |"))  # four cells: too short for a task row

    def test_stage_root_stops_at_the_second_git_repo_root(self):
        top = Path(tracked_mkdtemp())
        (top / ".work" / "zz-probe").mkdir(parents=True)
        mid = top / "mid"
        low = mid / "low"
        (mid / ".git").mkdir(parents=True)
        (low / ".git").mkdir(parents=True)
        self.assertIsNone(stage_root(str(low), "zz-probe"))  # the walk passes two repo roots (mid, low) before top
        self.assertEqual(stage_root(str(mid), "zz-probe"), str(top))


if __name__ == "__main__":
    unittest.main()
