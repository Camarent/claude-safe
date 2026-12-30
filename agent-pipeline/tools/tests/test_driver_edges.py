"""Edges not covered elsewhere: driver.run_script refusal and output cut, driver.orch failure."""

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import cli_wave, driver, graph, graph_batch, graph_merge_steps
from pipeline.configuration import AUDIT_HISTORY_DIR, AUDIT_HISTORY_INDEX, SCRIPT_OUTPUT_MAX
from tests.support.tmpdirs import tracked_mkdtemp

AUDITOR_HEADER = "# sec-auditor, dev (abcdef1234)\n\nfindings\n"


class TestDriver(unittest.TestCase):
    def test_run_script_refuses_outside_tools(self):
        r = driver.run_script("rm -rf /", ".")
        self.assertTrue(r["error"])
        self.assertIn("refused script", r["result"])

    def test_run_script_cuts_long_output_but_keeps_verdict_line(self):
        cmd = f"{driver.SCRIPT_PREFIX}x.py"
        out = "VERDICT: DONE\n" + "z" * (SCRIPT_OUTPUT_MAX * 2)
        done = SimpleNamespace(returncode=0, args=[], communicate=lambda timeout=None: (out, ""))
        with (
            mock.patch.object(driver, "script_timeout", return_value=600),
            mock.patch.object(driver.subprocess, "Popen", return_value=done),
        ):
            r = driver.run_script(cmd, ".")
        self.assertFalse(r["error"])
        self.assertTrue(r["result"].startswith("VERDICT: DONE\n...\n"))
        self.assertLessEqual(len(r["result"]), SCRIPT_OUTPUT_MAX + 30)

    def test_orch_failure_asks_main(self):
        bad = SimpleNamespace(returncode=2, stdout="", stderr="boom")
        with mock.patch.object(driver, "run_py", return_value=bad):
            r = driver.orch("next", "s", ".")
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("boom", r["message"])

    def test_orch_inproc_exit_and_json_line(self):
        from pipeline import cli_orch

        def fail(argv):
            print("x")
            raise SystemExit(2)

        def ok(argv):
            print('{"action": "done"}')

        with mock.patch.object(cli_orch, "main", fail):
            self.assertEqual(driver.orch_inproc("next", "s", ".")["action"], "ask_main")
        with mock.patch.object(cli_orch, "main", ok):
            self.assertEqual(driver.orch_inproc("next", "s", "."), {"action": "done"})

    def test_orch_inproc_other_exception_and_exit_text(self):  # review audit M1
        from pipeline import cli_orch

        def boom(argv):
            raise RuntimeError("git hung")

        def refuse(argv):
            raise SystemExit("orch: stage plan found in x")

        with mock.patch.object(cli_orch, "main", boom):
            r = driver.orch_inproc("next", "s", ".")
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("git hung", r["message"])
        with mock.patch.object(cli_orch, "main", refuse):
            r = driver.orch_inproc("next", "s", ".")
        self.assertIn("stage plan found in x", r["message"])


class BlockedTaskRun(unittest.TestCase):
    """A blocked task stops only what depends on it: independent ready tasks of this and later waves still run."""

    def setUp(self):
        self.a = SimpleNamespace(dir=".", stage="s")
        self.tasks = [
            {"id": "t1", "wave": 1, "depends": []},  # blocked
            {"id": "t2", "wave": 1, "depends": []},
            {"id": "t3", "wave": 2, "depends": []},
            {"id": "t4", "wave": 2, "depends": ["t1"]},
            {"id": "t5", "wave": 2, "depends": ["t4"]},  # waits on t4, which waits on the blocked t1: held transitively
        ]
        self.done: set = set()
        self.dispatched: list = []

    def _steps(self, _a, _evs, members, _n):
        return [
            {"action": "ask_main", "message": "t1 BLOCKED: boom"} if t["id"] == "t1" else {"action": "dispatch", "task": t["id"]}
            for t in members
            if t["id"] not in self.done
        ]

    def _next_step(self, _a, t, _h, step_id):
        # t1 is blocked from the start; a finished task has no step left; any other task dispatches
        if t["id"] == "t1":
            return {"action": "ask_main", "message": "t1 BLOCKED: boom"}
        if t["id"] in self.done:
            return None
        return {"action": "dispatch", "task": t["id"], "id": step_id}

    def _run_until_settled(self, flags=None):
        # the driver's loop: a dispatch runs (here: marks done), then the run is asked again; an ask ends it
        evs: list = []
        for _ in range(10):
            with (
                mock.patch.object(graph, "_wave_steps", side_effect=self._steps),
                mock.patch.object(graph, "next_step", side_effect=self._next_step),
                mock.patch.object(graph_batch, "next_step", side_effect=self._next_step),
            ):
                r = graph._run_waves(self.a, evs, self.tasks, flags or {"merge": False}, 0)
            if r is None or r["action"] != "dispatch":
                return r or {}
            for d in r["dispatches"]:
                self.dispatched.append(d["task"])
                self.done.add(d["task"])
                evs.append({"ev": "dispatch", "task": d["task"], "id": d["id"], "agent": "dev", "role": "dev", "model": "haiku", "why": None})
        raise AssertionError("run did not settle")

    def test_independent_tasks_run_before_exit_with_the_block(self):
        r = self._run_until_settled()
        self.assertEqual(sorted(self.dispatched), ["t2", "t3"])
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("t1 BLOCKED: boom", r["message"])

    def test_backlog_wave_merge_waits_for_the_blocked_task(self):
        self.done |= {"t2", "t3"}  # every independent task is finished; t1 is still blocked
        with mock.patch.object(graph, "_merge_tail", return_value=None) as tail:
            r = self._run_until_settled()
        tail.assert_not_called()  # no merge of the finished work past the block
        self.assertEqual(r["action"], "ask_main")

    def test_dependent_of_blocked_task_never_starts(self):
        r = self._run_until_settled()
        self.assertNotIn("t4", self.dispatched)
        self.assertNotIn("t5", self.dispatched)  # t5 waits on t4 only: held through t4, not dispatched
        self.assertIn("(held back by them, not started: t4, t5)", r["message"])

    def test_no_depends_stage_merges_nothing_while_a_task_is_blocked(self):
        self.tasks = [{"id": "t1", "wave": 1, "depends": []}, {"id": "t2", "wave": 1, "depends": []}]  # t1 blocked, t2 finished
        self.done.add("t2")
        with mock.patch.object(graph_merge_steps, "partial_merge", return_value=None) as partial:
            r = self._run_until_settled({"merge": True})
        partial.assert_not_called()  # without Depends lines the merge waits until every task is settled
        self.assertEqual(r["action"], "ask_main")

    def test_run_loop_exits_blocked_after_the_independent_wave(self):
        # the real cli_wave loop: the independent dispatch runs first, then the ask ends the run with EXIT_BLOCKED
        replies = [
            {"action": "dispatch", "dispatches": [{"task": "t2", "agent": "dev"}]},
            {"action": "ask_main", "message": "t1 BLOCKED: boom"},
        ]
        a = SimpleNamespace(stage="s", dir=".", max_dispatches=None, max_budget_usd=None)
        c = SimpleNamespace(w="/unused", cost=0.0, log="/unused/orch.jsonl", metrics="/unused/metrics.jsonl", tasks=lambda: {})
        with (
            mock.patch.object(cli_wave.driver, "orch_inproc", side_effect=replies),
            mock.patch.object(cli_wave, "_limit_hit", return_value=None),
            mock.patch.object(cli_wave, "order_by_model", side_effect=lambda ds: ds),
            mock.patch.object(
                cli_wave.driver, "run_slots", side_effect=lambda _ctx, ask, admit: (ask(), ask())[1]
            ) as run_slots,  # the dispatch decision, then ask_main
            mock.patch.object(cli_wave.progress, "status_line", return_value=""),
            mock.patch.object(cli_wave, "_LiveEvents"),
            mock.patch.object(cli_wave.entry, "write_blocked"),
            mock.patch.object(cli_wave.metrics, "total_line"),
        ):
            rc = cli_wave.run_loop(a, c)
        run_slots.assert_called_once()
        self.assertEqual(rc, cli_wave.EXIT_BLOCKED)


class StageArchiveWiring(unittest.TestCase):
    """run_one archives a finished stage auditor report into the audited repo's history (the archive_stage_report call)."""

    def setUp(self):
        self.a_dir = tracked_mkdtemp(prefix="synthetic-project-")
        self.w = os.path.join(self.a_dir, ".work", "s")
        os.makedirs(self.w)
        with open(os.path.join(self.a_dir, "AUDIT.md"), "w", encoding="utf-8") as fh:
            fh.write("audit\n")
        self.c = SimpleNamespace(a=SimpleNamespace(dir=self.a_dir, stage="s"), dir=self.a_dir, stage="s", w=self.w, log=os.path.join(self.w, "orch.jsonl"))

    def finished_auditor(self, c, d, f, args, workers=None):
        """A finished sec-auditor session: it writes its report to the report path and returns the same text."""
        with open(f, "w", encoding="utf-8") as fh:
            fh.write(AUDITOR_HEADER)
        return {"result": AUDITOR_HEADER}

    def test_finished_stage_auditor_report_lands_in_history_and_is_indexed(self):
        dispatch = {"id": "a1", "agent": "sec-auditor", "model": "sonnet", "prompt": "p", "task": "audit-sec"}
        with (
            mock.patch.object(driver, "_dev_session", side_effect=self.finished_auditor),
            mock.patch.object(driver, "orch", return_value={"verdict": "PASS"}),
        ):
            driver.run_one(self.c, dispatch)
        history = os.path.join(self.a_dir, AUDIT_HISTORY_DIR)
        with open(os.path.join(history, AUDIT_HISTORY_INDEX), encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn(" sec-auditor s abcdef1234 PASS ", lines[0])
        self.assertEqual([n for n in os.listdir(history) if n != AUDIT_HISTORY_INDEX], [lines[0].split()[-1]])


if __name__ == "__main__":
    unittest.main()
