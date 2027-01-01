"""scope_list: the files a job changed outside its Predicted paths, with a diff stat, in the stage's scope report."""

import contextlib
import io
import json
import os
import shlex
import subprocess
import sys
import types
import unittest
import unittest.mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import scope_list, steps_review, worktree
from pipeline.configuration import DEV, DONE, EV_REPORT, REPORTS_DIR, SCOPE_EMPTY_NOTE, SCOPE_REPORT_NAME, VERDICT_PREFIX
from tests.support.tmpdirs import tracked_mkdtemp


class ScopeListTest(unittest.TestCase):
    TID = "task-1"  # the job's task id, fixed for every test here

    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = unittest.mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.t = tracked_mkdtemp()
        self.m = f"{self.t}/main"
        os.makedirs(self.m)
        os.makedirs(f"{self.t}/.work/s")
        self.cfg()
        self.sh("-C", self.m, "init", "-q", "-b", "dev")
        with open(f"{self.m}/f", "w") as f:
            f.write("x")
        with open(f"{self.m}/.git/info/exclude", "a") as f:
            f.write(".wt\n.work\n")
        self.sh("-C", self.m, "add", "f")
        self.sh("-C", self.m, "commit", "-qm", "i")
        with open(f"{self.t}/.work/s/{self.TID}.md", "w") as f:
            f.write("Predicted paths: src/widget.py\nGoal: change x\n")
        self.root = worktree.create(self.t, "s", self.TID)["root"]
        self.report = f"{self.t}/.work/s/{REPORTS_DIR}/{SCOPE_REPORT_NAME.format(task=self.TID)}"

    def sh(self, *cmd):
        subprocess.run(["git", *cmd], check=True, capture_output=True)

    def cfg(self):
        with open(f"{self.t}/pipeline.local.json", "w") as f:
            json.dump({"repo": "main", "branch_work": "dev", "worktrees": True}, f)

    def commit(self, *names, text="new"):
        for n in names:
            os.makedirs(os.path.dirname(f"{self.root}/{n}"), exist_ok=True)
            with open(f"{self.root}/{n}", "w") as f:
                f.write(text)
        self.sh("-C", self.root, "add", "-A")
        self.sh("-C", self.root, "commit", "-qm", "job")

    def run_step(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = scope_list.main(["--stage", "s", "--task", self.TID, "--dir", self.t])
        with open(self.report, encoding="utf-8") as f:
            return code, out.getvalue(), f.read()

    def test_listed_source_file_with_its_diff_stat(self):
        self.commit("src/widget.py", "core/a.py")
        code, out, body = self.run_step()
        self.assertEqual(code, 0)
        self.assertIn(f"{VERDICT_PREFIX}{DONE}", out)
        self.assertIn("- core/a.py: +1 -0", body)
        self.assertNotIn("src/widget.py", body)

    def test_listed_test_change_is_listed_and_not_failed(self):
        self.commit("src/widget.py", "tests/test_widget.py")
        code, out, body = self.run_step()
        self.assertEqual(code, 0)
        self.assertIn(f"{VERDICT_PREFIX}{DONE}", out)
        self.assertIn("- tests/test_widget.py: +1 -0", body)
        self.assertNotIn("FAIL", out)

    def test_runs_as_a_script_the_way_the_driver_launches_it(self):
        self.commit("src/widget.py")
        cmd = [sys.executable, "-I", scope_list.__file__, "--stage", "s", "--task", self.TID, "--dir", self.t]
        done = subprocess.run(cmd, capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(f"{VERDICT_PREFIX}{DONE}", done.stdout)

    def test_command_the_scope_step_dispatches_runs_and_writes_the_report(self):
        self.commit("src/widget.py", "core/a.py")
        log = [{"ev": EV_REPORT, "id": "dv1", "task": self.TID, "role": DEV, "verdict": DONE, "file": "dv1.md"}]
        a = types.SimpleNamespace(stage="s", dir=self.t, orch_events=log)
        disp = steps_review._scope_script(a, {"id": self.TID}, log, "rid")
        if disp is None:
            self.fail("the scope step dispatched nothing")
        done = subprocess.run(shlex.split(disp["prompt"]), capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertIn(f"{VERDICT_PREFIX}{DONE}", done.stdout)
        with open(self.report, encoding="utf-8") as f:
            self.assertEqual(f.read(), "- core/a.py: +1 -0\n")

    def test_empty_case_writes_the_configured_sentence(self):
        self.commit("src/widget.py")
        code, out, body = self.run_step()
        self.assertEqual(code, 0)
        self.assertIn(f"{VERDICT_PREFIX}{DONE}", out)
        self.assertEqual(body, SCOPE_EMPTY_NOTE + "\n")
