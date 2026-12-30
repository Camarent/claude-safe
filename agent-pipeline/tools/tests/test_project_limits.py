"""Per-project limits (LIMIT_SETTINGS): each has today's value as its default, an override in pipeline.json stops a real `sleep`, and the time-out text
names the setting and its value. An unknown name in `tool_settings` is a warning."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import qrun
import ui_shots
import ux_run
from audit import final_check
from localmodel import localdev
from pipeline import acceptance, claude, driver, driver_script, extra_tools, feature_install, pr_base, pr_checks, session, util
from pipeline.configuration import (
    ENV_DRIVER_RUN,
    ENV_GATE_KIND,
    ENV_SCRIPT_TIMEOUT,
    ENV_TIMEOUT,
    GATE_KIND_MUTATION,
    GATE_STEP_CEILINGS,
    GATE_TIMEOUT_S,
    LIMIT_SETTINGS,
    TOOL_ENV_PREFIX,
    literals,
    tool_setting,
    workspace_of,
)
from retro import incidents

SLEEP = "sleep 20"  # far above every override here: only the limit ends it in time
SHORT_S = 0.3
DEFAULTS = {
    "ACCEPTANCE_TIMEOUT_S": 900,
    "LONG_CMD_TIMEOUT_S": 900,
    "PR_GATE_TIMEOUT_S": 1800,
    "MUTATION_GATE_TIMEOUT_S": 300,
    "SESSION_TIMEOUT_S": 1800,
    "GATE_GROUP_MAX_WORKERS": 4,
}


class _Workspace(unittest.TestCase):
    """A project folder and a job worktree folder in it that holds no pipeline.json; the cwd is neither."""

    def setUp(self):
        patch = mock.patch.dict(os.environ)
        patch.start()
        self.addCleanup(patch.stop)
        for key in (ENV_DRIVER_RUN, ENV_GATE_KIND, ENV_SCRIPT_TIMEOUT, ENV_TIMEOUT, *(TOOL_ENV_PREFIX + n for n in LIMIT_SETTINGS)):
            os.environ.pop(key, None)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.job = os.path.join(self.dir, ".wt", "s", "task-1", "repo")
        os.makedirs(self.job)
        self.settings()

    def settings(self, **block):
        with open(os.path.join(self.dir, "pipeline.json"), "w", encoding="utf-8") as f:
            json.dump({"branch_release": "main", "tool_settings": block}, f)

    def assert_stopped(self, run):
        """-> the result of RUN, which must end long before SLEEP does."""
        started = time.monotonic()
        res = run()
        self.assertLess(time.monotonic() - started, 10)
        return res


class DefaultsTest(_Workspace):
    def test_no_setting_keeps_todays_values(self):
        self.assertEqual({n: tool_setting(n, self.dir) for n in DEFAULTS}, DEFAULTS)

    def test_a_job_worktree_reads_the_limits_of_its_workspace(self):
        self.assertEqual(workspace_of(self.job), self.dir)
        with open(os.path.join(self.job, "pipeline.json"), "w", encoding="utf-8") as f:
            f.write("{}")  # a tracked copy in the job worktree does not hide the workspace
        self.assertEqual(workspace_of(self.job), self.dir)


class AcceptanceLimitTest(_Workspace):
    def run_step(self):
        """-> (verdict, text) of an acceptance run with one sleeping command, in place of the git worktree a plain folder."""
        folder = os.path.join(self.dir, ".work", "f")
        os.makedirs(folder)
        with open(os.path.join(folder, "Plan.md"), "w", encoding="utf-8") as f:
            f.write(f"# Plan\n\n## Acceptance checklist\n- cmd: `{SLEEP}`\n")
        with (
            mock.patch.object(acceptance, "_add_worktree", return_value=self.job),
            mock.patch.object(acceptance, "_drop_worktree"),
            mock.patch.object(acceptance, "_populate", return_value=[]),
        ):
            return acceptance.run(self.dir, "f", "f")

    def test_the_override_stops_the_command_and_the_advice_names_it(self):
        self.settings(acceptance_timeout_s=SHORT_S)
        verdict, text = self.assert_stopped(self.run_step)
        self.assertEqual(verdict, "BLOCKED")
        self.assertIn("1 command(s) hit `acceptance_timeout_s` = 0.3", text)
        advice = "\n".join(incidents.render(incidents.scan(self.dir, "f"), "f"))
        self.assertIn("over limit 0.3s: raise tool_settings.acceptance_timeout_s", advice)
        self.assertNotIn("script_timeout_s", advice)

    def test_the_step_limit_holds_a_longer_command_limit(self):
        for script, key in (("acceptance_step.py", "acceptance_timeout_s"), ("pr_steps.py", "pr_gate_timeout_s")):
            with self.subTest(script=script):
                self.settings()
                plain = driver_script.script_step_limit({}, f"python3 -I /t/{script}", self.dir)
                self.settings(**{key: 5000})
                longer = driver_script.script_step_limit({}, f"python3 -I /t/{script}", self.dir)
                self.assertEqual(longer - plain, (5000 - 1800) * GATE_STEP_CEILINGS)


class LongCommandLimitTest(_Workspace):
    TEXT = "hit `long_cmd_timeout_s` = 0.3"

    def setUp(self):
        super().setUp()
        self.settings(long_cmd_timeout_s=SHORT_S)

    def test_ui_shots(self):
        ok, text = self.assert_stopped(lambda: ui_shots.run_shots(SLEEP, os.path.join(self.dir, "out"), self.job))
        self.assertFalse(ok)
        self.assertIn(self.TEXT, text)

    def test_localdev_test_run(self):
        r = self.assert_stopped(lambda: localdev._code_test(SLEEP, self.job))
        self.assertEqual(r.returncode, 1)
        self.assertIn(self.TEXT, r.stderr)

    def test_extra_tool_run_reads_the_project_of_the_cwd(self):
        with mock.patch("os.getcwd", return_value=self.dir):
            rc, text = self.assert_stopped(lambda: extra_tools.run(SLEEP.split()))
        self.assertEqual(rc, 127)
        self.assertIn(self.TEXT, text)

    def test_install_check(self):
        r = self.assert_stopped(lambda: feature_install._run_install_cmd(f"exec {SLEEP}", "b", self.job, subprocess.run))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(self.TEXT, r.stderr)

    def test_ux_screenshots(self):
        os.makedirs(os.path.join(self.dir, ".work", "s"))
        with open(os.path.join(self.dir, "AUDIT.md"), "w", encoding="utf-8") as f:
            f.write("```ux\nurl: http://127.0.0.1:1/\n```\n")
        fake = os.path.join(self.dir, "bin")
        os.makedirs(fake)
        with open(os.path.join(fake, "node"), "w", encoding="utf-8") as f:
            f.write(f"#!/bin/sh\nexec {SLEEP}\n")
        os.chmod(os.path.join(fake, "node"), 0o755)
        os.environ["PATH"] = f"{fake}{os.pathsep}{os.environ['PATH']}"
        out = io.StringIO()
        with mock.patch.object(ux_run, "up", return_value=True), contextlib.redirect_stdout(out):
            self.assert_stopped(lambda: ux_run.main(["--dir", self.dir, "--stage", "s"]))
        self.assertIn("VERDICT: FAIL", out.getvalue())
        self.assertIn(self.TEXT, out.getvalue())


class PrGateLimitTest(_Workspace):
    def test_the_override_stops_the_gate_and_is_named(self):
        self.settings(pr_gate_timeout_s=SHORT_S)
        with self.assertRaisesRegex(pr_base.BlockedError, "hit `pr_gate_timeout_s` = 0.3"):
            self.assert_stopped(lambda: pr_checks._run_gate(pr_base.run, f"exec {SLEEP}", self.job))

    def test_another_block_does_not_name_the_limit(self):
        def refuse(args, cwd, timeout):
            raise pr_base.BlockedError("sh: not found")

        with self.assertRaises(pr_base.BlockedError) as cm:
            pr_checks._run_gate(refuse, "true", self.job)
        self.assertEqual(str(cm.exception), "sh: not found")


class MutationLimitTest(_Workspace):
    def reviewer_env(self):
        """-> the env the driver adds to a reviewer session of this workspace."""
        seen = {}

        def fake(args, cwd, **options):
            seen.update(options["env_extra"])
            return {}

        c = SimpleNamespace(dir=self.dir, stage="s", w=os.path.join(self.dir, ".work", "s"), session=fake)
        with (
            mock.patch.object(driver, "review_begin", return_value=""),
            mock.patch.object(driver, "review_reset", return_value=""),
            mock.patch.object(driver, "scratch_env", return_value={}),
            mock.patch.object(driver, "reviewer_env", return_value={}),
            mock.patch.object(driver, "review_root", return_value=self.job),
        ):
            driver._review_session(c, {"id": "r1", "agent": "reviewer", "task": "task-1"}, "report.md", [])
        return seen

    def test_the_override_reaches_a_check_in_a_folder_without_pipeline_json(self):
        self.settings(mutation_gate_timeout_s=1)
        with tempfile.TemporaryDirectory() as bare:
            r = self.assert_stopped(
                lambda: subprocess.run(
                    [sys.executable, "-I", os.path.join(util.TOOLS, "qrun.py"), "--", "sh", "-c", SLEEP],
                    cwd=bare,
                    env={**os.environ, **self.reviewer_env()},
                    capture_output=True,
                    text=True,
                    check=False,
                )
            )
        self.assertEqual(r.returncode, 124)
        self.assertIn("qrun: timeout after 1 s (mutation_gate_timeout_s)", r.stdout)

    def test_no_override_goes_above_the_agent_tool_cap(self):
        os.environ[ENV_GATE_KIND] = GATE_KIND_MUTATION
        os.environ[f"{TOOL_ENV_PREFIX}MUTATION_GATE_TIMEOUT_S"] = str(GATE_TIMEOUT_S * 2)
        self.assertEqual(qrun._limit(), (GATE_TIMEOUT_S, qrun.AGENT_CAP_NAME))

    def test_the_name_is_that_of_the_limit_that_cuts(self):
        os.environ[ENV_DRIVER_RUN] = "1"
        with mock.patch("os.getcwd", return_value=self.dir):
            self.assertEqual(qrun._limit()[1], "script_timeout_s")
        os.environ[ENV_SCRIPT_TIMEOUT] = "7"
        self.assertEqual(qrun._limit(), (7, ENV_SCRIPT_TIMEOUT))


class SessionLimitTest(_Workspace):
    def run_session(self, timeout=None):
        """-> the reason the driver logs for a session of a sleeping `claude` in the job worktree."""
        fake = os.path.join(self.dir, "bin")
        os.makedirs(fake, exist_ok=True)
        with open(os.path.join(fake, "claude"), "w", encoding="utf-8") as f:
            f.write(f"#!/bin/sh\nexec {SLEEP}\n")
        os.chmod(os.path.join(fake, "claude"), 0o755)
        os.environ["PATH"] = f"{fake}{os.pathsep}{os.environ['PATH']}"
        return driver.session_end_reason(self.assert_stopped(lambda: session.session([], self.job, timeout)))

    def test_the_override_stops_the_session_and_is_named(self):
        self.settings(session_timeout_s=SHORT_S)
        self.assertEqual(self.run_session(), "wall cap: hit `session_timeout_s` = 0.3")

    def test_the_env_wins_and_is_named_instead(self):
        self.settings(session_timeout_s=50)
        os.environ[ENV_TIMEOUT] = str(SHORT_S)
        self.assertEqual(self.run_session(), "wall cap: hit env WAVE_TIMEOUT = 0.3")

    def test_a_timeout_the_caller_sets_names_no_setting(self):
        self.assertEqual(self.run_session(SHORT_S), "wall cap")

    def test_default(self):
        self.assertEqual(claude.default_timeout(self.job), 1800)


class GateGroupLimitTest(_Workspace):
    def most_at_once(self):
        """-> how many of 6 commands of one group ran at the same time."""
        lock, state = threading.Lock(), {"now": 0, "max": 0}

        def runner(args, **kw):
            with lock:
                state["now"] += 1
                state["max"] = max(state["max"], state["now"])
            time.sleep(0.05)  # KEEP: the overlap is what is measured
            with lock:
                state["now"] -= 1
            return subprocess.CompletedProcess(args, 0, "", "")

        cmds = [f"true {i}" for i in range(6)]
        final_check.run_all(cmds, self.job, {}, runner=runner, groups=dict.fromkeys(cmds, "g"))
        return state["max"]

    def test_the_override_caps_the_group(self):
        self.settings(gate_group_max_workers=1)
        self.assertEqual(self.most_at_once(), 1)

    def test_default_cap(self):
        self.assertLessEqual(self.most_at_once(), 4)


class UnknownNameTest(_Workspace):
    def warnings(self, **block):
        self.settings(**block)
        literals._warn_unknown.cache_clear()
        self.addCleanup(literals._warn_unknown.cache_clear)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            tool_setting("SCRIPT_TIMEOUT_S", self.dir)
            tool_setting("PR_GATE_TIMEOUT_S", self.dir)
        return err.getvalue().splitlines()

    def test_a_typo_is_named_once(self):
        lines = self.warnings(acceptance_timout_s=5)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("unknown name `acceptance_timout_s` in `tool_settings` is ignored", lines[0])

    def test_known_names_are_silent(self):
        self.assertEqual(self.warnings(acceptance_timeout_s=5, max_tries=3), [])


if __name__ == "__main__":
    unittest.main()
