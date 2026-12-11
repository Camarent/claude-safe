"""A pipeline moved or changed under a running driver stops it for a relaunch (pipeline_moved, cli_wave.run_loop); a gate whose script cannot start is not red tests (final_check, merge_wave._gate_step). Temp dirs stand in for TOOLS; no driver and no model run."""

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
from pipeline import cli_wave, driver, entry
from pipeline import pipeline_moved as pm
from pipeline.configuration import BLOCKED, GATE_NOT_START_MARK, MERGE_RED_MARK
from tests.support.tmpdirs import tracked_mkdtemp


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


class FingerprintTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.tools = os.path.join(self.repo, "agent-pipeline", "tools")
        _write(os.path.join(self.tools, "a.py"), "x = 1\n")
        _write(os.path.join(self.tools, "pipeline", "b.py"), "y = 1\n")

    def test_unchanged_tools_names_nothing(self):
        before = pm.fingerprint(self.tools, self.repo)
        self.assertEqual(pm.changed(before, self.tools, self.repo), [])

    def test_changed_file_is_named(self):
        before = pm.fingerprint(self.tools, self.repo)
        _write(os.path.join(self.tools, "pipeline", "b.py"), "y = 2\n")
        self.assertEqual(pm.changed(before, self.tools, self.repo), [os.path.join("pipeline", "b.py")])

    def test_removed_file_is_named(self):
        before = pm.fingerprint(self.tools, self.repo)
        os.remove(os.path.join(self.tools, "a.py"))
        self.assertEqual(pm.changed(before, self.tools, self.repo), ["a.py"])

    def test_bytecode_cache_is_not_fingerprinted(self):
        before = pm.fingerprint(self.tools, self.repo)
        _write(os.path.join(self.tools, "__pycache__", "a.cpython-313.pyc"), "junk")
        self.assertEqual(pm.changed(before, self.tools, self.repo), [])

    def test_edited_test_file_is_not_fingerprinted(self):
        _write(os.path.join(self.tools, "tests", "test_x.py"), "x = 1\n")
        before = pm.fingerprint(self.tools, self.repo)
        _write(os.path.join(self.tools, "tests", "test_x.py"), "x = 2\n")
        self.assertEqual(pm.changed(before, self.tools, self.repo), [])
        _write(os.path.join(self.tools, "pipeline", "b.py"), "y = 3\n")
        self.assertEqual(pm.changed(before, self.tools, self.repo), [os.path.join("pipeline", "b.py")])

    def test_tools_outside_the_repo_is_never_watched(self):
        installed = tracked_mkdtemp()
        _write(os.path.join(installed, "a.py"), "x = 1\n")
        self.assertIsNone(pm.fingerprint(installed, self.repo))
        _write(os.path.join(installed, "a.py"), "x = 2\n")
        self.assertEqual(pm.changed(None, installed, self.repo), [])

    def test_repo_without_pipeline_files_fingerprints_empty(self):
        empty = tracked_mkdtemp()
        missing_tools = os.path.join(empty, "agent-pipeline", "tools")
        before = pm.fingerprint(missing_tools, empty)
        self.assertEqual(before, {})
        self.assertEqual(pm.changed(before, missing_tools, empty), [])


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


class DriverStopTest(unittest.TestCase):
    def setUp(self):
        self.root = tracked_mkdtemp()
        self.tools = os.path.join(self.root, "agent-pipeline", "tools")
        self.step = os.path.join(self.tools, "step.py")
        _write(self.step, "x = 1\n")
        self.stage = os.path.join(self.root, "stage")
        os.makedirs(self.stage)

    def test_pipeline_moved_during_a_step_stops_before_the_dispatch(self):
        calls = []

        def step_moves_pipeline(*_args, **_kw):
            calls.append(1)
            if len(calls) > 1:  # a driver that ignores the move would run on to here: end the loop
                return {"action": "done", "message": ""}
            _write(self.step, "x = 2\n")  # the pipeline changes while the driver takes its step
            return {"action": "dispatch", "dispatches": []}

        a = types.SimpleNamespace(dir=self.root, stage="later", max_budget_usd=None)
        c = types.SimpleNamespace(w=self.stage, cost=0.0, mwave=0)
        with (
            unittest.mock.patch.object(cli_wave, "TOOLS", self.tools),
            unittest.mock.patch.object(driver, "orch_inproc", side_effect=step_moves_pipeline),
            unittest.mock.patch.object(cli_wave, "_run_wave") as run_wave,
            unittest.mock.patch.object(cli_wave, "_limit_hit", return_value=None),
            unittest.mock.patch.object(cli_wave.metrics, "total_line"),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            with self.assertRaises(pm.Moved) as moved:
                cli_wave.run_loop(a, c)
            code = moved.exception.stop()
        self.assertEqual(code, cli_wave.EXIT_BLOCKED)
        run_wave.assert_not_called()
        with open(os.path.join(self.stage, "BLOCKED.md"), encoding="utf-8") as fh:
            blocked = fh.read()
        self.assertIn("pipeline moved or changed under the running driver: relaunch", blocked)
        self.assertIn("run later", blocked)
        self.assertIn("step.py", blocked)


class RestartTest(unittest.TestCase):
    """main restarts a moved driver after its locks are released; a test never execs (restart is injected)."""

    def setUp(self):
        self.root = tracked_mkdtemp()
        self.tools = os.path.join(self.root, "agent-pipeline", "tools")
        self.step = os.path.join(self.tools, "step.py")
        _write(self.step, "x = 1\n")
        self.captured = {}

    def _orch(self, moves):
        """-> a driver step: MOVES true changes the pipeline during the step and asks for a dispatch; else the run is done."""

        def step(*_args, **_kw):
            if not moves:
                return {"action": "done", "message": ""}
            _write(self.step, "x = 2\n")
            return {"action": "dispatch", "dispatches": []}

        return step

    def _main(self, moves, restart):
        def keep_locks(a, c):
            self.captured["a"], self.captured["c"] = a, c
            return cli_wave.run_loop(a, c)

        out = io.StringIO()
        with (
            unittest.mock.patch.object(cli_wave, "TOOLS", self.tools),
            unittest.mock.patch.object(cli_wave, "_closed_by_merged_pr", return_value=False),
            unittest.mock.patch.object(cli_wave, "_run_locked", side_effect=keep_locks),
            unittest.mock.patch.object(driver, "orch_inproc", side_effect=self._orch(moves)),
            unittest.mock.patch.object(cli_wave, "_run_wave"),
            unittest.mock.patch.object(cli_wave, "_limit_hit", return_value=None),
            unittest.mock.patch.object(cli_wave.metrics, "total_line"),
            contextlib.redirect_stdout(out),
        ):
            return cli_wave.main(["run", "--stage", "later", "--dir", self.root], restart=restart)

    def test_changed_tools_restarts_once_with_locks_released_and_no_block(self):
        seen: dict[str, int | bool] = {}

        def restart():
            seen["calls"] = seen.get("calls", 0) + 1
            a, c = self.captured["a"], self.captured["c"]
            seen["locks"] = os.path.exists(os.path.join(c.w, cli_wave.STAGE_LOCK)) or os.path.exists(cli_wave._checkout_lock(a))
            seen["block"] = os.path.exists(os.path.join(c.w, "BLOCKED.md"))
            return 0

        self._main(moves=True, restart=restart)
        self.assertEqual(seen["calls"], 1)
        self.assertFalse(seen["locks"])
        self.assertFalse(seen["block"])

    def test_restart_that_cannot_exec_stops_blocked_with_the_moved_line(self):
        def restart():
            raise OSError("script gone")

        code = self._main(moves=True, restart=restart)
        self.assertEqual(code, cli_wave.EXIT_BLOCKED)
        with open(os.path.join(self.captured["c"].w, "BLOCKED.md"), encoding="utf-8") as fh:
            self.assertIn(pm.MOVED_LINE, fh.read())

    def test_start_fingerprint_is_taken_once_per_process(self):
        a = types.SimpleNamespace(dir=self.root, stage="later", max_budget_usd=None)
        c = types.SimpleNamespace(w=os.path.join(self.root, "stage"), cost=0.0, mwave=0)
        with (
            unittest.mock.patch.object(cli_wave, "TOOLS", self.tools),
            unittest.mock.patch.object(driver, "orch_inproc", side_effect=self._orch(moves=False)),
            unittest.mock.patch.object(cli_wave.metrics, "total_line"),
        ):
            self.assertEqual(cli_wave.run_loop(a, c), 0)  # first phase run: the baseline is taken
            _write(self.step, "x = 3\n")  # a change between two phase runs of one feature
            with self.assertRaises(pm.Moved):
                cli_wave.run_loop(a, c)

    def test_phase_stage_relaunch_line_names_the_feature(self):
        a = types.SimpleNamespace(dir=self.root, stage="later/phases/01-fixer", max_budget_usd=None)
        c = types.SimpleNamespace(w=os.path.join(self.root, "stage"), cost=0.0, mwave=0)
        os.makedirs(c.w)
        with (
            unittest.mock.patch.object(cli_wave, "TOOLS", self.tools),
            unittest.mock.patch.object(driver, "orch_inproc", side_effect=self._orch(moves=True)),
            unittest.mock.patch.object(cli_wave, "_limit_hit", return_value=None),
            unittest.mock.patch.object(cli_wave.metrics, "total_line"),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            with self.assertRaises(pm.Moved) as moved:
                cli_wave.run_loop(a, c)
            moved.exception.stop()
        with open(os.path.join(c.w, "BLOCKED.md"), encoding="utf-8") as fh:
            blocked = fh.read()
        self.assertIn("run later", blocked)
        self.assertNotIn(entry.PHASES_SEP, blocked)


if __name__ == "__main__":
    unittest.main()
