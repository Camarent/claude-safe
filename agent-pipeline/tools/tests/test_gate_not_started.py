"""A gate that could not start is BLOCKED at every gate caller, and only when its text STARTS WITH GATE_NOT_START_MARK on the 127 rc (final_check.not_started, report; taskgates.run; branches._run_preflight). Temp dirs and injected runners stand in for the gates; no driver and no model run."""

import os
import sys
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audit import final_check as fc
from audit import taskgates
from pipeline import branches
from pipeline.configuration import BLOCKED, DONE, FAIL, GATE_NOT_START_MARK, GATE_NOT_START_RC, GATE_TIME_WARN_KEY
from tests.support.tmpdirs import tracked_mkdtemp

NOT_STARTED = (GATE_NOT_START_RC, f"{GATE_NOT_START_MARK}: missing script gone.py")


class NotStartedRuleTest(unittest.TestCase):
    def test_constant_is_127(self):
        self.assertEqual(GATE_NOT_START_RC, 127)

    def test_only_red_result_at_127_with_mark_prefix_is_not_started(self):
        res = [("cmd", NOT_STARTED[0], 0, NOT_STARTED[1])]
        self.assertTrue(fc.not_started(res))

    def test_red_gate_whose_output_merely_contains_the_phrase_stays_red(self):
        res = [("cmd", 1, 0, f"FAILED test_x: the log says {GATE_NOT_START_MARK} somewhere")]
        self.assertFalse(fc.not_started(res))
        self.assertTrue(fc.report(res).startswith("VERDICT: FAIL"))

    def test_mark_prefix_at_another_rc_stays_red(self):
        res = [("cmd", 1, 0, f"{GATE_NOT_START_MARK}: printed by a test")]
        self.assertFalse(fc.not_started(res))

    def test_not_started_mixed_with_a_real_red_stays_fail(self):
        res = [("cmd", NOT_STARTED[0], 0, NOT_STARTED[1]), ("other", 1, 0, "FAILED test_x")]
        self.assertFalse(fc.not_started(res))
        self.assertTrue(fc.report(res).startswith("VERDICT: FAIL"))

    def test_green_results_are_not_started(self):
        self.assertFalse(fc.not_started([("cmd", 0, 0, "ok")]))


class ReportVerdictTest(unittest.TestCase):
    def test_not_started_report_is_blocked_with_the_mark(self):
        text = fc.report([("cmd", NOT_STARTED[0], 0, NOT_STARTED[1])])
        self.assertTrue(text.startswith("VERDICT: BLOCKED"))
        self.assertIn(GATE_NOT_START_MARK, text)
        self.assertNotIn("VERDICT: FAIL", text)


class RunOnceTest(unittest.TestCase):
    def test_missing_script_is_127_with_mark_and_never_started(self):
        root = tracked_mkdtemp()
        tools = os.path.join(root, "tools")
        os.makedirs(tools)

        def must_not_run(args, **kw):
            raise AssertionError("a gate whose script is missing must not be started")

        with unittest.mock.patch.object(fc, "TOOLS", tools):
            res = fc.run_all([f"python3 -I {tools}/gone.py"], root, dict(os.environ), runner=must_not_run)
        self.assertEqual(res[0][1], GATE_NOT_START_RC)
        self.assertTrue(res[0][3].startswith(GATE_NOT_START_MARK))
        self.assertTrue(fc.not_started(res))

    def test_spawn_error_is_127_with_mark(self):
        def boom(args, **kw):
            raise OSError("no such file")

        res = fc.run_all(["fast"], tracked_mkdtemp(), dict(os.environ), runner=boom)
        self.assertEqual(res[0][1], GATE_NOT_START_RC)
        self.assertTrue(res[0][3].startswith(GATE_NOT_START_MARK))


class TaskGatesBlockedTest(unittest.TestCase):
    def _run(self, res):
        d = tracked_mkdtemp()
        with (
            unittest.mock.patch.object(taskgates, "project", return_value={GATE_TIME_WARN_KEY: {}}),
            unittest.mock.patch.object(taskgates.testrun, "workdir", return_value=d),
            unittest.mock.patch.object(taskgates, "_gate_commands", return_value=(["cmd"], None)),
            unittest.mock.patch.object(taskgates, "_skip_reason", return_value=("", "sha1")),
            unittest.mock.patch.object(taskgates, "test_env", return_value={}),
            unittest.mock.patch.object(taskgates, "repo_dir", return_value=d),
            unittest.mock.patch.object(taskgates, "_run_gates", return_value=(res, [], {}, {}, [])),
            unittest.mock.patch.object(taskgates, "_extra", return_value=""),
            unittest.mock.patch.object(taskgates.gatewatch, "snapshot", return_value={}),
            unittest.mock.patch.object(taskgates.final_check, "log_gate_cmds", return_value=[]),
        ):
            verdict, text = taskgates.run("s", "task-1", d, runner=None, git=None, run_id="1")
        return verdict, text, os.path.exists(taskgates.sha_file(d, "s", "task-1"))

    def test_not_started_gate_is_blocked_not_fail_and_writes_no_green_sha(self):
        verdict, text, sha_written = self._run([("cmd", NOT_STARTED[0], 0, NOT_STARTED[1])])
        self.assertEqual(verdict, BLOCKED)
        self.assertIn(GATE_NOT_START_MARK, text)
        self.assertNotIn("VERDICT: FAIL", text)
        self.assertFalse(sha_written)

    def test_real_red_stays_fail(self):
        verdict, _, _ = self._run([("cmd", 1, 0, "FAILED test_x")])
        self.assertEqual(verdict, FAIL)

    def test_green_stays_done(self):
        verdict, _, _ = self._run([("cmd", 0, 0, "ok")])
        self.assertEqual(verdict, DONE)


class BasePreflightBlockedTest(unittest.TestCase):
    def test_not_started_base_gate_names_the_mark_and_skips_the_red_base(self):
        folder = tracked_mkdtemp()
        a = unittest.mock.Mock(dir=folder, known_red=())
        cfg: dict = {}
        with (
            unittest.mock.patch.object(fc, "commands", return_value=["cmd"]),
            unittest.mock.patch.object(fc, "gate_names", return_value={}),
            unittest.mock.patch.object(fc, "gate_groups", return_value={}),
            unittest.mock.patch.object(fc, "run_all", return_value=[("cmd", NOT_STARTED[0], 0, NOT_STARTED[1])]),
            unittest.mock.patch.object(branches, "test_env", return_value={}),
            unittest.mock.patch.object(branches, "_red_base_message", side_effect=AssertionError("the red base must not be called")) as rb,
            unittest.mock.patch.object(branches, "_known_red_ids", return_value=[]) as kr,
        ):
            text = branches._run_preflight(a, cfg, folder, folder, "")
        self.assertIn(GATE_NOT_START_MARK, text)
        rb.assert_not_called()
        kr.assert_not_called()


if __name__ == "__main__":
    unittest.main()
