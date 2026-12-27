"""A gate whose script cannot start is not red tests (final_check, merge_wave._gate_step); a driver keeps running when its pipeline files change under it (cli_wave.run_loop). Temp dirs stand in for TOOLS; no driver and no model run."""

import contextlib
import io
import os
import sys
import types
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import merge_wave
from audit import final_check as fc
from pipeline import cli_wave, driver
from pipeline import pipeline_moved as pm
from pipeline.configuration import BLOCKED, GATE_NOT_START_MARK, MERGE_RED_MARK
from tests.support.tmpdirs import tracked_mkdtemp


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


class MissingScriptTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.tools = os.path.join(self.repo, "agent-pipeline", "tools")
        _write(os.path.join(self.tools, "present.py"), "")

    def test_present_script_is_not_missing(self):
        cmd = f"python3 -I {self.tools}/present.py --check"
        self.assertEqual(pm.missing_scripts(cmd, self.repo, self.tools), [])

    def test_absent_script_under_tools_is_named(self):
        cmd = f"python3 -I {self.tools}/gone.py --check"
        self.assertEqual(pm.missing_scripts(cmd, self.repo, self.tools), [os.path.join("gone.py")])

    def test_script_outside_tools_is_not_judged(self):
        cmd = "python3 -I scripts/other.py"
        self.assertEqual(pm.missing_scripts(cmd, self.repo, self.tools), [])

    def test_unbalanced_quote_is_no_missing_script(self):
        self.assertEqual(pm.missing_scripts("python3 'oops", self.repo, self.tools), [])


class GateNotStartTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.tools = os.path.join(self.repo, "agent-pipeline", "tools")
        _write(os.path.join(self.tools, "present.py"), "")

    def test_missing_script_is_marked_and_never_run(self):
        def must_not_run(args, **kw):
            raise AssertionError("a gate whose script is missing must not be started")

        cmd = f"python3 -I {self.tools}/gone.py"
        with unittest.mock.patch.object(fc, "TOOLS", self.tools):
            res = fc.run_all([cmd], self.repo, dict(os.environ), runner=must_not_run)
        self.assertEqual(res[0][1], 127)
        self.assertIn(GATE_NOT_START_MARK, res[0][3])
        self.assertTrue(fc.not_started(res))

    def test_spawn_error_is_marked(self):
        def boom(args, **kw):
            raise OSError("no such file")

        res = fc.run_all(["fast"], self.repo, dict(os.environ), runner=boom)
        self.assertIn(GATE_NOT_START_MARK, res[0][3])
        self.assertIn("cannot run", res[0][3])

    def test_real_failing_test_stays_red_and_unmarked(self):
        res = fc.run_all(["echo 'FAILED test_x'; exit 3"], self.repo, dict(os.environ))
        self.assertEqual(res[0][1], 3)
        self.assertNotIn(GATE_NOT_START_MARK, res[0][3])
        self.assertFalse(fc.not_started(res))

    def test_merge_gate_that_did_not_start_is_blocked_not_red_tests(self):
        results = [("cmd", 127, 0, f"{GATE_NOT_START_MARK}: missing script gone.py")]
        with (
            unittest.mock.patch.object(merge_wave, "_passed_gates", return_value={}),
            unittest.mock.patch.object(merge_wave, "_log_skipped"),
            unittest.mock.patch.object(merge_wave, "_gate_results", return_value=results),
            unittest.mock.patch.object(merge_wave, "_drop_merged", return_value=[]) as dm,
        ):
            verdict, text = merge_wave._gate_step(self.repo, "s", [], {}, self.repo, ["cmd"], None, [])
        self.assertEqual(verdict, BLOCKED)
        self.assertIn(GATE_NOT_START_MARK, text)
        self.assertNotIn(MERGE_RED_MARK, text)
        dm.assert_not_called()

    def test_merge_gate_real_red_stays_fail(self):
        results = [("cmd", 1, 0, "FAILED test_x")]
        with (
            unittest.mock.patch.object(merge_wave, "_passed_gates", return_value={}),
            unittest.mock.patch.object(merge_wave, "_log_skipped"),
            unittest.mock.patch.object(merge_wave, "_gate_results", return_value=results),
            unittest.mock.patch.object(merge_wave, "_drop_merged", return_value=[]),
        ):
            verdict, text = merge_wave._gate_step(self.repo, "s", [], {}, self.repo, ["cmd"], None, [])
        self.assertIsNot(verdict, BLOCKED)
        self.assertIn(MERGE_RED_MARK, text)


class ToolsChangeTest(unittest.TestCase):
    def setUp(self):
        self.root = tracked_mkdtemp()
        self.tools = os.path.join(self.root, "agent-pipeline", "tools")
        self.step = os.path.join(self.tools, "step.py")
        _write(self.step, "x = 1\n")
        self.stage = os.path.join(self.root, "stage")
        os.makedirs(self.stage)

    def test_tool_file_changed_between_steps_still_dispatches_the_next_step(self):
        calls = []

        def step(*_args, **_kw):
            calls.append(1)
            if len(calls) == 1:
                _write(self.step, "x = 2\n")  # the pipeline changes between two steps
                return {"action": "dispatch", "dispatches": []}
            if len(calls) == 2:
                return {"action": "dispatch", "dispatches": []}
            return {"action": "done", "message": ""}

        a = types.SimpleNamespace(dir=self.root, stage="backlog", max_budget_usd=None)
        c = types.SimpleNamespace(
            w=self.stage,
            dir=self.root,
            stage="backlog",
            wave=0,
            sess=[],
            cost=0.0,
            mwave=0,
            log=os.path.join(self.stage, "orch.jsonl"),
            metrics=os.path.join(self.stage, "metrics.jsonl"),
            tasks=lambda: {},
        )
        with (
            unittest.mock.patch.object(driver, "orch_inproc", side_effect=step),
            unittest.mock.patch.object(cli_wave, "_limit_hit", return_value=None),
            unittest.mock.patch.object(cli_wave, "_LiveEvents"),
            unittest.mock.patch.object(cli_wave.progress, "status_line", return_value=""),
            unittest.mock.patch.object(cli_wave.metrics, "total_line"),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            code = cli_wave.run_loop(a, c)
        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 3)  # two empty decisions, then done: the loop asks again after an empty one
        self.assertFalse(os.path.exists(os.path.join(self.stage, "BLOCKED.md")))


if __name__ == "__main__":
    unittest.main()
