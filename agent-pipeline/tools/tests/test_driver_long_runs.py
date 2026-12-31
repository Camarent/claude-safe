"""Driver-run commands are held to the script ceiling, not the agent cap; a slow passed one is recorded for the retro; agent sessions never see the driver marker."""

import os
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import qrun
import testrun
from audit import final_check
from pipeline import (
    claude,
    driver_script,
    gate_slots,
    graph_merge_steps,
    phases,
    phases_test,
    pr_mode,
    review_checks,
    slow_suite,
    steps_review,
    steps_verify,
    util,
    worktree_check,
)
from pipeline.configuration import (
    ENV_DRIVER_RUN,
    ENV_GATE_KIND,
    ENV_SCRIPT_TIMEOUT,
    ENV_SLOW_LOG,
    ENV_SLOW_STEP,
    GATE_KIND_MUTATION,
    GATE_STEP_CEILINGS,
    GATE_TIMEOUT_S,
    LIMIT_SETTINGS,
    MUTATION_GATE_TIMEOUT_S,
    SLOW_PASS_KIND,
)
from retro import incidents

WARN_ENV = "CS_SLOW_PASS_WARN_S"


class _Env(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(os.environ)
        patch.start()
        self.addCleanup(patch.stop)
        for key in (ENV_DRIVER_RUN, ENV_GATE_KIND, ENV_SCRIPT_TIMEOUT, ENV_SLOW_LOG, ENV_SLOW_STEP, WARN_ENV):
            os.environ.pop(key, None)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.log = os.path.join(self.dir, "slow.jsonl")


class CeilingTest(_Env):
    def test_the_agent_cap_holds_outside_a_driver_run(self):
        self.assertEqual(qrun._timeout(), GATE_TIMEOUT_S)
        self.assertEqual(util.command_timeout(GATE_TIMEOUT_S), GATE_TIMEOUT_S)

    def test_a_driver_run_gets_the_script_ceiling(self):
        os.environ[ENV_DRIVER_RUN] = "1"
        self.assertEqual(qrun._timeout(), util.script_timeout())
        self.assertGreater(util.command_timeout(GATE_TIMEOUT_S), GATE_TIMEOUT_S)

    def test_a_mutation_check_keeps_its_own_cap(self):
        os.environ.update({ENV_DRIVER_RUN: "1", ENV_GATE_KIND: GATE_KIND_MUTATION})
        self.assertEqual(qrun._timeout(), MUTATION_GATE_TIMEOUT_S)

    def test_an_agent_session_never_gets_the_marker(self):
        os.environ[ENV_DRIVER_RUN] = "1"
        self.assertNotIn(ENV_DRIVER_RUN, claude.session_env([], {}))

    def test_a_test_line_and_the_job_check_outlive_the_agent_cap(self):
        os.environ[ENV_DRIVER_RUN] = "1"
        seen = []

        def runner(argv, **kw):
            seen.append(kw["timeout"])
            return subprocess.CompletedProcess(argv, 0, "", "")

        testrun._run_line(self.dir, "true", runner, gate_slots.Slots(0))
        self.assertEqual(seen, [util.script_timeout()])
        with mock.patch.object(worktree_check, "GATE_TIMEOUT_S", 0.01):
            passed, tail = worktree_check.run_check(f"{sys.executable} -c 'import time; time.sleep(0.2)'", self.dir)
        self.assertTrue(passed, tail)

    def test_only_a_gate_step_holds_several_ceilings(self):
        os.environ[ENV_SCRIPT_TIMEOUT] = "100"
        cfg = {"pr_checks_timeout": 0.5}
        other = driver_script.script_step_limit(cfg, "python3 -I /t/plan_testrun.py --dir .")
        self.assertEqual(driver_script.script_step_limit(cfg, "python3 -I /t/audit/taskgates.py --dir .") - other, 100 * (GATE_STEP_CEILINGS - 1))

    def test_gate_commands_carry_the_project_limits_to_folders_without_pipeline_json(self):
        seen = {}

        def runner(argv, **kw):
            seen.update(kw["env"])
            return subprocess.CompletedProcess(argv, 0, "", "")

        with mock.patch.object(util, "tool_setting", return_value=3600.0):
            final_check.run_all(["true"], self.dir, {}, runner=runner)
        self.assertEqual((seen["CS_SCRIPT_TIMEOUT_S"], seen[WARN_ENV]), ("3600.0", "3600.0"))


class RealStepCommandTest(_Env):
    def _commands(self):
        """-> {name: command line} of every test or gate step, built by the code that dispatches it."""
        a = SimpleNamespace(dir=self.dir, stage="s")
        task, info = {"id": "task-1"}, {"root": self.dir, "base": "b"}
        final = SimpleNamespace(a=a, stage="s", name="s", last_phase=True, flags={"test": True})
        os.makedirs(os.path.join(self.dir, ".work", "s"))
        with open(os.path.join(self.dir, ".work", "s", "Plan.md"), "w", encoding="utf-8") as f:
            f.write("plan")
        with mock.patch.object(phases, "acceptance_items", return_value=[("cmd:", "true")]):
            acceptance = next(phases._acceptance(final))[0]
        with mock.patch.object(steps_review, "project", return_value={"job_check_cmd": "true"}), mock.patch.object(steps_review, "job_info", return_value=info):
            done = {"ev": "report", "role": "dev", "verdict": "DONE", "id": "d1"}
            job_check = steps_review._job_check_script(a, task, [done], "r")
        return {
            "testrun": steps_review.run_test_script(a, task, "r")["prompt"],
            "taskgates": steps_review.taskgates_script(a, task, "r")["prompt"],
            "verify": steps_verify.command(a, "task-1"),
            "related tests": steps_review._review_check(a, task, "r", "tests", "why", info, {"test-cmd": '"pytest {files}"'})["prompt"],
            "job check": job_check["prompt"],
            "merge": graph_merge_steps.merge_cmd(a, "task-1"),
            "final test": phases_test._final_test_step(a, {"gates": ["true"]}, "task-1", "final-test", {"DONE"}, {"DONE"})["prompt"],
            "triage": phases_test._triage_step(a, "report.md", "")["prompt"],
            "acceptance": acceptance["prompt"],
            "pr": pr_mode.cmd(a, "x", "ready"),
        }

    def test_every_gate_step_holds_several_ceilings(self):
        os.environ[ENV_SCRIPT_TIMEOUT] = "100"
        cfg = {"pr_checks_timeout": 0.5}
        plain = driver_script.script_step_limit(cfg, "python3 -I /t/index_step.py")
        for name, cmd in self._commands().items():
            self.assertEqual(driver_script.script_step_limit(cfg, cmd) - plain, 100 * (GATE_STEP_CEILINGS - 1), f"{name}: {cmd}")


class ProjectLimitTest(_Env):
    def test_the_limits_are_read_from_the_dir_project_not_the_cwd(self):
        with open(os.path.join(self.dir, "pipeline.json"), "w", encoding="utf-8") as f:
            f.write('{"tool_settings": {"script_timeout_s": 77, "slow_pass_warn_s": 7}}')
        env = util.limit_env(self.dir)
        self.assertEqual((env["CS_SCRIPT_TIMEOUT_S"], env[WARN_ENV]), ("77.0", "7.0"))
        self.assertEqual(set(env), {f"CS_{name}" for name in LIMIT_SETTINGS})
        self.assertEqual(driver_script.script_step_limit({"pr_checks_timeout": 1}, "x.py", self.dir), 78)


class SlowPassTest(_Env):
    def rows(self):
        return slow_suite.slow_rows(self.log)

    def test_only_a_run_over_the_threshold_is_recorded(self):
        slow_suite.note_pass(self.log, "p", "s", GATE_TIMEOUT_S - 1)
        self.assertEqual(self.rows(), [])
        slow_suite.note_pass(self.log, "p", "s", GATE_TIMEOUT_S + 1)
        self.assertEqual([(r["kind"], r["limit"]) for r in self.rows()], [(SLOW_PASS_KIND, GATE_TIMEOUT_S)])

    def test_the_threshold_is_a_project_setting(self):
        with mock.patch.object(slow_suite, "tool_setting", return_value=10.0):
            slow_suite.note_pass(self.log, "p", "s", 11)
        self.assertEqual([r["limit"] for r in self.rows()], [10.0])

    def test_qrun_records_a_slow_pass_of_a_driver_step_and_no_red_run(self):
        os.environ.update({ENV_SLOW_LOG: self.log, ENV_SLOW_STEP: "testrun-1", WARN_ENV: "0.000001", "QRUN_NO_RECORD": "1"})
        with mock.patch("sys.stdout"):
            qrun.main(["--log", os.path.join(self.dir, "a.log"), "--", "false"])
            qrun.main(["--log", os.path.join(self.dir, "b.log"), "--", "true"])
        self.assertEqual([(r["kind"], r["step"]) for r in self.rows()], [(SLOW_PASS_KIND, "testrun-1")])

    def test_the_job_check_records_its_slow_pass(self):
        os.environ.update({ENV_SLOW_LOG: self.log, WARN_ENV: "0.000001"})
        self.assertTrue(worktree_check.run_check("true", self.dir)[0])
        self.assertEqual(len(self.rows()), 1)

    def test_bare_test_lines_and_review_checks_record_their_slow_pass(self):
        os.environ.update({ENV_SLOW_LOG: self.log, ENV_SLOW_STEP: "testrun-1", WARN_ENV: "0.000001"})
        testrun._run_line(self.dir, "true", testrun._run_group, gate_slots.Slots(0))
        testrun._run_lead(self.dir, ["true"], testrun._run_group)
        review_checks._run_test("true", self.dir)
        testrun._run_line(self.dir, "false", testrun._run_group, gate_slots.Slots(0))
        self.assertEqual(len(self.rows()), 3)

    def test_the_retro_warns_about_it(self):
        stage = os.path.join(self.dir, ".work", "s")
        slow_suite.note_pass(slow_suite.log_path(stage), "p", "testrun-1", GATE_TIMEOUT_S + 60)
        text = "\n".join(incidents.render(incidents.scan(self.dir, "s"), "s"))
        self.assertIn(f"warning, {SLOW_PASS_KIND} p testrun-1 passed in {GATE_TIMEOUT_S + 60}s", text)


if __name__ == "__main__":
    unittest.main()
