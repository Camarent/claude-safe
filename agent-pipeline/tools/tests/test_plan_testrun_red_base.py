"""plan testrun: a Test line that is a configured gate and red on the base is refused (judge, gate_cmds_of), and the feature driver's plan_phase returns that problem (fake runner, throwaway git repo; no real test suite runs)."""

import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_feature, cli_wave, plan_testrun
from tests.isolated import isolate_cwd
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

TASK = "task-1"
TEST_FILE = "tests/test_x.py"
TEST_ID = f"{TEST_FILE}::test_a"
FAILED = f"FAILED {TEST_ID} - AssertionError: 2 != 3\n"
GATE_CMD = "scripts/dev.sh check"
GATE_CFG = {"gates": [{"name": "check", "cmd": GATE_CMD}]}


class RedBaseJudge(unittest.TestCase):
    def setUp(self):
        self.wt = tracked_mkdtemp()
        os.makedirs(os.path.join(self.wt, "tests"))
        with open(os.path.join(self.wt, TEST_FILE), "w", encoding="utf-8") as f:
            f.write("def test_a():\n    assert False\n")

    def test_refuses_configured_gate_with_or_without_qrun(self):  # C2
        gates = plan_testrun.gate_cmds_of(GATE_CFG)
        for cmd in (GATE_CMD, f"cs-qrun -- {GATE_CMD}"):
            with self.subTest(cmd=cmd):
                msg = plan_testrun.judge(TASK, cmd, 1, "boom", wt=self.wt, gate_cmds=gates)
                self.assertIn(TASK, msg)
                self.assertIn("gate", msg)

    def test_gate_that_passes_is_accepted(self):  # C2, exit 0
        gates = plan_testrun.gate_cmds_of(GATE_CFG)
        self.assertEqual(plan_testrun.judge(TASK, f"cs-qrun -- {GATE_CMD}", 0, "ok", wt=self.wt, gate_cmds=gates), "")

    def test_refuses_a_line_that_cannot_run_but_exits_zero(self):
        msg = plan_testrun.judge(TASK, "scripts/dev.sh pytest x || true", 0, "command not found", wt=self.wt)
        self.assertIn("cannot run", msg)

    def test_gate_cmds_include_merge_final_and_job_check(self):  # C2 config reach
        cfg = {
            "gates": [{"name": "a", "cmd": "a-gate"}],
            "gates_merge": [{"name": "b", "cmd": "b-gate"}],
            "gates_final": [{"name": "c", "cmd": "c-gate"}],
            "job_check_cmd": "cs-qrun -- j-gate",
        }
        self.assertEqual(plan_testrun.gate_cmds_of(cfg), {"a-gate", "b-gate", "c-gate", "j-gate"})

    def test_accepts_a_failing_test_line_whatever_its_output_names(self):  # the exit code and the command decide, not the output
        self.assertEqual(plan_testrun.judge(TASK, f"scripts/dev.sh pytest {TEST_FILE}", 1, FAILED, wt=self.wt), "")

    def test_accepts_other_failing_command(self):  # C4: a negated grep that must fail before the work is done
        msg = plan_testrun.judge(TASK, "! grep -q needle notes.txt", 1, "", wt=self.wt, gate_cmds=plan_testrun.gate_cmds_of(GATE_CFG))
        self.assertEqual(msg, "")


class PlanPhaseRedBase(unittest.TestCase):
    def setUp(self):
        isolate_cwd(self)
        self.d = tracked_mkdtemp()
        git(self.d, "init", "-q", "-b", "master")  # own repo: the testrun worktree is a checkout of its HEAD
        os.makedirs(os.path.join(self.d, "tests"))
        with open(os.path.join(self.d, TEST_FILE), "w", encoding="utf-8") as f:
            f.write("def test_a():\n    assert False\n")
        git(self.d, "add", TEST_FILE)
        git(self.d, "commit", "-q", "-m", "init")
        self.folder = os.path.join(self.d, ".work", "F", "phases", "02-b")
        os.makedirs(self.folder)
        with open(os.path.join(self.folder, "TASKS.md"), "w", encoding="utf-8") as t:
            t.write(f"## Tasks\n- [ ] {TASK} one - owner: haiku - review: task\n\n## Graph\nGraph: depends\n")
        with open(os.path.join(self.folder, TASK + ".md"), "w", encoding="utf-8") as t:
            t.write(f"Type: code\nPredicted paths: {TEST_FILE}\nTest: {GATE_CMD}\nDone: the feature works\n")
        with open(os.path.join(self.d, "pipeline.json"), "w", encoding="utf-8") as t:
            json.dump(GATE_CFG, t)
        self.a = cli_wave.argparse.Namespace(feature="F", dir=self.d)
        self.phase = {"dir": "02-b", "goal": "b", "done_when": "true", "depends": [], "paths": [TEST_FILE], "status": "open", "tasks": 0}
        self.sessions = []

    def fake_session(self, args, *_, **__):
        self.sessions.append(args[args.index("--agent") + 1])
        return {}

    def test_plan_phase_refuses_a_gate_that_is_red_on_the_base(self):  # C7
        runs = []

        def runner(wt, cmd, env):
            runs.append(cmd)
            return 1, FAILED

        out = StringIO()
        with (
            mock.patch.object(cli_feature, "phase_ctx"),
            mock.patch.object(cli_feature.session_mod, "session", side_effect=self.fake_session),
            mock.patch.object(cli_feature.plan_check_stage, "check_stage", return_value=(1, [])),
            redirect_stdout(out),
        ):
            probs = cli_feature.plan_phase(self.a, self.phase, runner=runner)
        self.assertEqual(runs, [GATE_CMD])
        self.assertEqual(len(probs), 1)
        self.assertIn("configured gate", probs[0])
        self.assertIn(TASK, probs[0])
        self.assertEqual(self.sessions, ["architect"])  # no review session after a refused phase plan


if __name__ == "__main__":
    unittest.main()
