"""cs-plan task and batch refuse a task that would take the stage past max_tasks; below the cap the task is written."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan
from tests.support.tmpdirs import tracked_mkdtemp


def task_argv(i, d):
    return ["task", "--stage", "S", "--id", str(i), "--title", f"t{i}", "--paths", f"src/f{i}.py", "--test", "true", "--done", "ok", "--dir", d]


class TaskCap(unittest.TestCase):
    def stage(self, n):
        d = tracked_mkdtemp()
        cli_plan.main(["stage-init", "--stage", "S", "--goal", "g", "--dir", d])
        for i in range(1, n + 1):
            self.assertEqual(cli_plan.main(task_argv(i, d)), 0)
        return d, os.path.join(d, ".work", "S")

    def test_task_past_the_cap_is_refused_and_writes_nothing(self):
        d, s = self.stage(30)
        before = sorted(os.listdir(s))
        with open(os.path.join(s, "TASKS.md"), "rb") as f:
            tasks_before = f.read()
        self.assertEqual(cli_plan.main(task_argv(31, d)), 2)
        self.assertEqual(sorted(os.listdir(s)), before)
        self.assertFalse(os.path.exists(os.path.join(s, "task-31.md")))
        with open(os.path.join(s, "TASKS.md"), "rb") as f:
            self.assertEqual(f.read(), tasks_before)

    def test_refusal_message_says_to_merge_tasks(self):
        import contextlib
        import io

        d, _ = self.stage(30)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            cli_plan.main(task_argv(31, d))
        self.assertIn("merge tasks", err.getvalue())
        self.assertIn("max_tasks", err.getvalue())

    def test_task_below_the_cap_is_written(self):
        d, s = self.stage(29)
        self.assertEqual(cli_plan.main(task_argv(30, d)), 0)
        self.assertTrue(os.path.exists(os.path.join(s, "task-30.md")))

    def test_batch_past_the_cap_adds_none(self):
        d, s = self.stage(29)
        entries = [{"id": str(i), "title": f"t{i}", "paths": f"src/f{i}.py", "test": "true", "done": "ok"} for i in (30, 31)]
        path = os.path.join(tracked_mkdtemp(), "tasks.json")
        with open(path, "w") as f:
            json.dump(entries, f)
        self.assertEqual(cli_plan.main(["batch", "--stage", "S", "--file", path, "--dir", d]), 2)
        self.assertFalse(os.path.exists(os.path.join(s, "task-30.md")))
        self.assertFalse(os.path.exists(os.path.join(s, "task-31.md")))


if __name__ == "__main__":
    unittest.main()
