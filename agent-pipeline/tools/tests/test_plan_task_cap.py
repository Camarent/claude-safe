"""max_tasks and the plan tool: a plan in the making may pass it (the check advises); a stage that runs takes no task past it."""

import contextlib
import io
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

    def start(self, s):
        with open(os.path.join(s, "orch.jsonl"), "w") as f:
            f.write('{"ev": "dispatch", "task": "task-1", "id": "a1"}\n')

    def test_a_plan_in_the_making_may_pass_the_cap(self):
        d, s = self.stage(30)
        self.assertEqual(cli_plan.main(task_argv(31, d)), 0)
        self.assertTrue(os.path.exists(os.path.join(s, "task-31.md")))

    def test_a_stage_that_runs_takes_no_task_past_the_cap(self):
        d, s = self.stage(31)
        self.start(s)
        with open(os.path.join(s, "TASKS.md"), "rb") as f:
            before = f.read()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(cli_plan.main(task_argv(32, d)), 2)
        self.assertIn("max_tasks", err.getvalue())
        self.assertFalse(os.path.exists(os.path.join(s, "task-32.md")))
        with open(os.path.join(s, "TASKS.md"), "rb") as f:
            self.assertEqual(f.read(), before)

    def test_a_batch_past_the_cap_of_a_running_stage_adds_none(self):
        d, s = self.stage(30)
        self.start(s)
        entries = [{"id": str(i), "title": f"t{i}", "paths": f"src/f{i}.py", "test": "true", "done": "ok"} for i in (31, 32)]
        path = os.path.join(tracked_mkdtemp(), "tasks.json")
        with open(path, "w") as f:
            json.dump(entries, f)
        self.assertEqual(cli_plan.main(["batch", "--stage", "S", "--file", path, "--dir", d]), 2)
        self.assertFalse(os.path.exists(os.path.join(s, "task-31.md")))


if __name__ == "__main__":
    unittest.main()
