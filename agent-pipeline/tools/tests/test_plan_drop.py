"""cs-plan drop-task removes a task a fix plan added: its row, its file and the dependencies on it; no other task."""

import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan
from tests.support.tmpdirs import tracked_mkdtemp

ROWS = "- task-1 a - review: task\n- task-2 b - review: task\n- task-3 c - review: task - depends: task-2\n"


class DropTaskTest(unittest.TestCase):
    def setUp(self):
        self.d = Path(tracked_mkdtemp())
        self.stage = self.d / ".work" / "s"
        self.stage.mkdir(parents=True)
        (self.stage / "TASKS.md").write_text(f"# s\nGraph: depends\n\n## Tasks\n{ROWS}\n## Graph\n", encoding="utf-8")
        for n, head in ((1, ""), (2, "Origin: fix-plan\n"), (3, "Origin: fix-plan\nDepends: task-2\n")):
            (self.stage / f"task-{n}.md").write_text(f"# task-{n}: x\n{head}Test: x\nDone: y\n", encoding="utf-8")

    def drop(self, n, *more):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = cli_plan.main(["drop-task", "--dir", str(self.d), "--stage", "s", "--id", str(n), *more])
        return code, err.getvalue()

    def test_the_task_and_the_dependency_on_it_are_gone(self):
        self.assertEqual(self.drop(2), (0, ""))
        rows = (self.stage / "TASKS.md").read_text(encoding="utf-8")
        self.assertNotIn("task-2", rows)
        self.assertIn("- task-3 c", rows)
        self.assertFalse((self.stage / "task-2.md").exists())
        self.assertNotIn("task-2", (self.stage / "task-3.md").read_text(encoding="utf-8"))

    def fix_session(self):
        """The fix plan that wrote task-2 and task-3 still runs: its tasks get the Origin header only after its report."""
        event = {"ev": "dispatch", "task": "fix-plan-1", "id": "a1", "role": "architect", "kind": "fix-plan", "known": ["task-1"]}
        (self.stage / "orch.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")
        for n in (2, 3):
            text = f"# task-{n}: x\nAnswers: s-a1#{n}\n\nPredicted paths: f{n}.py\n\nTest: x\nDone: C1: note {n}\nturns <= 25\n"
            (self.stage / f"task-{n}.md").write_text(text, encoding="utf-8")

    def test_the_session_that_wrote_a_task_can_drop_it(self):
        self.fix_session()
        self.assertEqual(self.drop(3, "--into", "2"), (0, ""))
        self.assertEqual(self.drop(1)[0], 2)

    def test_the_notes_of_a_dropped_task_move(self):
        self.fix_session()
        code, err = self.drop(3)
        self.assertEqual(code, 2)
        self.assertIn("--into", err)
        self.drop(3, "--into", "2")
        text = (self.stage / "task-2.md").read_text(encoding="utf-8")
        self.assertIn("Answers: s-a1#2, s-a1#3\n", text)
        self.assertIn("Predicted paths: f2.py, f3.py\n", text)
        self.assertIn("C1: note 2\nC2: note 3\nturns <= 25", text)
        for n in (1, 2, 9):
            with self.subTest(into=n):
                self.assertEqual(self.drop(2, "--into", str(n))[0], 2)

    def test_a_task_of_notes_goes_and_moves_nothing(self):
        self.fix_session()
        asked = [{"id": "W1", "audit": "audit-arch", "severity": "wrong", "place": "", "text": "x"}]
        event = {"ev": "dispatch", "task": "fix-plan-1", "id": "a1", "role": "architect", "kind": "fix-plan", "known": ["task-1"], "findings_asked": asked}
        (self.stage / "orch.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")
        (self.stage / "task-2.md").write_text("# task-2: x\nAnswers: audit-arch/W1\n\nTest: x\nDone: y\n", encoding="utf-8")
        self.assertEqual(self.drop(3), (0, ""))
        self.assertIn("audit-arch/W1", self.drop(2)[1])

    def test_a_planned_a_started_and_an_unknown_task_stay(self):
        (self.stage / "orch.jsonl").write_text(json.dumps({"ev": "dispatch", "task": "task-3", "id": "a1"}) + "\n", encoding="utf-8")
        for n, why in ((1, "no task of a fix plan"), (3, "already started"), (9, "unknown task")):
            with self.subTest(n=n):
                code, err = self.drop(n)
                self.assertEqual(code, 2)
                self.assertIn(why, err)
        self.assertEqual(len(list(self.stage.glob("task-*.md"))), 3)


if __name__ == "__main__":
    unittest.main()
