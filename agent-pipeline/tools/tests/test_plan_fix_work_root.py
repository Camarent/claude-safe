"""A plan-fix architect session gets the project's `.work` dir as a read root; a plain plan session does not (the vibe run builds its read dirs from that flag)."""

import os
import shutil
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_run, vibe_prompt
from pipeline.configuration import WORK_DIR


class PlanFixWorkRoot(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.seen: list[list[str]] = []

        def fake_session(args, *_ignored, **_kw):
            del _ignored, _kw  # the session signature of the real runner; the fake records only the args
            self.seen.append(list(args))
            return {"error": False, "result": "VERDICT: DONE", "seconds": 0, "cost_usd": 0}

        self.a = SimpleNamespace(dir=self.d, feature="f", session=fake_session)

    def run_session(self, tag):
        with mock.patch.object(plan_run, "step"), mock.patch.object(plan_run.metrics, "session_line"), mock.patch.object(plan_run, "write_text"):
            plan_run.session(self.a, {}, "sonnet", "prompt", tag)
        return self.seen[-1]

    def read_dirs(self, args):
        return vibe_prompt.session_inputs(args, self.d)[2]

    def test_plan_fix_session_reads_the_project_work_dir(self):
        args = self.run_session(plan_run.PLAN_FIX)
        self.assertIn(os.path.join(self.d, WORK_DIR), self.read_dirs(args))

    def test_claude_args_carry_the_work_dir_as_add_dir(self):
        args = self.run_session(plan_run.PLAN_FIX)
        self.assertEqual(args[args.index(os.path.join(self.d, WORK_DIR)) - 1], "--add-dir")

    def test_plain_plan_session_has_no_work_read_root(self):
        args = self.run_session("plan")
        self.assertNotIn(os.path.join(self.d, WORK_DIR), self.read_dirs(args))


if __name__ == "__main__":
    unittest.main()
