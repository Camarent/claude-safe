"""edit-task --field affected: replaces the `Affected tests:` line of task-N.md, or inserts it after the `Predicted paths:` line when the task file has none."""

import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan, plan_files
from tests.isolated import isolate_cwd
from tests.support.tmpdirs import tracked_mkdtemp

FLAGS = "no-merge no-test no-audit no-retro no-index no-push no-clean"


class EditAffected(unittest.TestCase):
    def setUp(self):
        isolate_cwd(self)
        self.d = tracked_mkdtemp()
        subprocess.run(["git", "-C", self.d, "init", "-q"], check=True)  # plan check wants Predicted paths inside a git repo
        self.w = Path(self.d, ".work", "s")
        Path(self.d, "pipeline.local.json").write_text(json.dumps({"gate": False, "testrun": False, "qualityrun": False}), encoding="utf-8")
        self.p("stage-init", "--stage", "s", "--goal", "g", "--flags", FLAGS)

    def p(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli_plan.main([*argv, "--dir", self.d])
        return rc, out.getvalue(), err.getvalue()

    def task_text(self):
        return (self.w / "task-1.md").read_text(encoding="utf-8")

    def write_task(self, text):
        (self.w / "task-1.md").write_text(text, encoding="utf-8")

    def make_task(self):
        self.p("task", "--stage", "s", "--id", "1", "--title", "Do 1", "--paths", "a/x.js", "--test", "t", "--done", "ok")
        # no importer in the temp repo: start from a task file with no Affected tests line
        self.write_task("\n".join(ln for ln in self.task_text().splitlines() if not ln.startswith("Affected tests:")) + "\n")

    def test_field_inserts_line_after_predicted_paths_when_absent(self):
        self.make_task()
        rc, _out, _err = self.p("edit-task", "--stage", "s", "--id", "1", "--field", "affected", "--value", "tests/test_x.py")
        self.assertEqual(rc, 0)
        lines = self.task_text().splitlines()
        i = next(i for i, ln in enumerate(lines) if ln.startswith("Predicted paths: "))
        self.assertIn("Affected tests: tests/test_x.py", lines)
        self.assertEqual(lines.index("Affected tests: tests/test_x.py"), i + 1)
        self.assertEqual(plan_files.task_affected_tests(self.task_text()), "tests/test_x.py")

    def test_field_replaces_existing_line(self):
        self.make_task()
        self.write_task(self.task_text().replace("Predicted paths: a/x.js\n", "Predicted paths: a/x.js\nAffected tests: old_test.py\n", 1))
        rc, _out, _err = self.p("edit-task", "--stage", "s", "--id", "1", "--field", "affected", "--value", "new_test.py")
        self.assertEqual(rc, 0)
        text = self.task_text()
        self.assertIn("Affected tests: new_test.py\n", text)
        self.assertNotIn("old_test.py", text)
        self.assertEqual(text.count("Affected tests:"), 1)
        self.assertEqual(plan_files.task_affected_tests(text), "new_test.py")


if __name__ == "__main__":
    unittest.main()
