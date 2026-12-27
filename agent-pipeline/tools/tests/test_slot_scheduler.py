"""Slot scheduler: a running step is waited for (not lost), the decision answers wait while something runs, the task cap counts running steps, and main-checkout steps keep clear of a merge batch."""

import contextlib
import os
import subprocess
import sys
import threading
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from unittest import mock

from pipeline import cli_orch, cli_wave_recover, driver, graph, graph_batch, graph_batch_merge, steps, steps_phase, util
from pipeline.configuration import EV_DISPATCH, MAX_PARALLEL_TASKS_KEY, ORCH_LOG, SCOUT, WEB_TESTER, WORK_DIR
from pipeline.run import Run
from pipeline.steps_research import next_research
from tests.support.tmpdirs import tracked_mkdtemp


def dispatch(i, task, role="dev"):
    return {"ev": EV_DISPATCH, "id": i, "task": task, "role": role}


def worktree_project(_dir):
    return {"worktrees": True}


class RunningNextTest(unittest.TestCase):
    def _next(self, in_flight):
        d = tracked_mkdtemp()
        w = os.path.join(d, WORK_DIR, "stg")
        os.makedirs(w)
        util.append_event(os.path.join(w, ORCH_LOG), dispatch("a1", "alpha"))
        a = types.SimpleNamespace(dir=d, stage="stg", in_flight=frozenset(in_flight))
        with mock.patch.object(cli_orch, "warm_index"):
            return cli_orch.next_decision(a)

    def test_running_dispatch_is_waited_for_by_next_decision(self):
        act = self._next({"a1"})
        self.assertEqual(act["action"], "wait")
        self.assertNotIn("never reported", act["message"])

    def test_dispatch_the_caller_does_not_run_is_still_asked(self):
        act = self._next(())
        self.assertEqual(act["action"], "ask_main")
        self.assertIn("never reported", act["message"])

    def test_failed_plan_check_is_wait_while_a_step_runs(self):
        with mock.patch.object(cli_orch, "plan_check_ask", return_value="plan check failed"):
            self.assertEqual(self._next({"a1"})["action"], "wait")


class WhileRunningTest(unittest.TestCase):
    def test_done_becomes_wait_while_a_step_runs(self):
        a = Run(dir="x", stage="stg", in_flight=frozenset({"a1"}))
        self.assertEqual(graph.while_running(a, {"action": "done", "message": "m"})["action"], "wait")

    def test_ask_main_becomes_wait_while_a_step_runs(self):
        a = Run(dir="x", stage="stg", in_flight=frozenset({"a1"}))
        self.assertEqual(graph.while_running(a, {"action": "ask_main", "message": "m"})["action"], "wait")

    def test_done_and_ask_stay_when_nothing_runs(self):
        a = Run(dir="x", stage="stg")
        self.assertEqual(graph.while_running(a, {"action": "done", "message": "m"})["action"], "done")
        self.assertEqual(graph.while_running(a, {"action": "ask_main", "message": "m"})["action"], "ask_main")

    def test_dispatch_is_not_changed_while_running(self):
        a = Run(dir="x", stage="stg", in_flight=frozenset({"a1"}))
        self.assertEqual(graph.while_running(a, {"action": "dispatch", "dispatches": []})["action"], "dispatch")


class RunningPhaseStepTest(unittest.TestCase):
    def test_running_parallel_step_is_wait_not_never_reported(self):
        st = {"id": "s1", "agent": "reviewer", "ok": ["PASS"]}
        evs = [dispatch("a1", "s1")]
        a = Run(dir="x", stage="stg", in_flight=frozenset({"a1"}))
        self.assertEqual(steps_phase.phase_step(a, evs, st), ("wait", ""))

    def test_unreported_parallel_step_not_running_still_asks(self):
        st = {"id": "s1", "agent": "reviewer", "ok": ["PASS"]}
        evs = [dispatch("a1", "s1")]
        a = Run(dir="x", stage="stg")
        self.assertEqual((steps_phase.phase_step(a, evs, st) or ("none", ""))[0], "ask")


class CapTest(unittest.TestCase):
    def test_running_task_step_counts_against_the_cap(self):
        d = tracked_mkdtemp()
        a = Run(dir=d, stage="stg", in_flight=frozenset({"a1"}))
        tasks = [{"id": "task-1"}, {"id": "task-2"}, {"id": "task-3"}]
        evs = [dispatch("a1", "task-1")]

        def fake_next(_a, task, _mine, rid):
            if task["id"] == "task-1":
                return {"action": "wait"}
            return {"action": "dispatch", "id": rid, "task": task["id"], "role": "dev"}

        def fake_startable(_graph, _started, _merged, _modes, room):
            return ["task-2", "task-3"][:room]

        with (
            mock.patch.object(graph_batch, "project", return_value={MAX_PARALLEL_TASKS_KEY: 2}),
            mock.patch.object(graph_batch, "next_step", side_effect=fake_next),
            mock.patch.object(graph_batch, "task_path_modes", return_value=set()),
            mock.patch.object(graph_batch, "startable", side_effect=fake_startable),
        ):
            batch = graph_batch.dispatch_batch(a, evs, tasks, {"merge": False}, 1, set())
        self.assertEqual([s["task"] for s in batch.dispatches], ["task-2"])

    def test_wait_answer_is_not_an_ask(self):
        batch = graph_batch.Batch()
        a = Run(dir=tracked_mkdtemp(), stage="stg")
        with mock.patch.object(graph_batch, "next_step", return_value={"action": "wait"}):
            graph_batch._take(batch, a, [], {"id": "task-1"}, 1)
        self.assertEqual((batch.dispatches, batch.asks), ([], []))


class MainCheckoutTest(unittest.TestCase):
    def test_scout_and_webtest_run_in_main_checkout(self):
        a = Run(dir="x", stage="stg")
        with mock.patch.object(graph_batch, "project", side_effect=worktree_project):
            self.assertTrue(graph_batch.main_checkout(a, {"role": SCOUT}))
            self.assertTrue(graph_batch.main_checkout(a, {"role": WEB_TESTER}))
            self.assertFalse(graph_batch.main_checkout(a, {"role": "dev"}))

    def test_main_step_in_flight_blocks_a_new_batch(self):
        a = Run(dir="x", stage="stg", in_flight=frozenset({"a1"}))
        evs = [dispatch("a1", "task-1", role=SCOUT)]
        with mock.patch.object(graph_batch, "project", side_effect=worktree_project):
            self.assertTrue(graph_batch.main_step_running(a, evs))
        evs = [dispatch("a1", "task-1", role="dev")]
        with mock.patch.object(graph_batch, "project", side_effect=worktree_project):
            self.assertFalse(graph_batch.main_step_running(a, evs))

    def test_open_merge_batch_holds_a_main_checkout_step(self):
        a = Run(dir=tracked_mkdtemp(), stage="stg")
        scout = {"action": "dispatch", "id": "a2", "task": "task-1", "role": SCOUT}
        with mock.patch.object(graph_batch, "project", side_effect=worktree_project), mock.patch.object(graph_batch, "next_step", return_value=scout):
            held = graph_batch.Batch(hold_main=True)
            graph_batch._take(held, a, [], {"id": "task-1"}, 1)
            free = graph_batch.Batch(hold_main=False)
            graph_batch._take(free, a, [], {"id": "task-1"}, 1)
        self.assertEqual(held.dispatches, [])
        self.assertEqual(len(free.dispatches), 1)


class LiveDispatchFileTest(unittest.TestCase):
    """Production wiring: the driver's wave marks its dispatches in flight, and the next decision reads that file."""

    def test_next_decision_waits_for_the_drivers_in_flight_file(self):
        d = tracked_mkdtemp()
        w = os.path.join(d, WORK_DIR, "stg")
        os.makedirs(w)
        util.append_event(os.path.join(w, ORCH_LOG), dispatch("a1", "alpha"))
        util.write_live_dispatch_ids(w, ["a1"])  # the driver's wave has a1 running
        a = types.SimpleNamespace(dir=d, stage="stg")  # no in_flight on the args: the production entry point
        with mock.patch.object(cli_orch, "warm_index"):
            act = cli_orch.next_decision(a)
        self.assertEqual(act["action"], "wait")
        self.assertNotIn("never reported", act["message"])

    def test_do_wave_marks_its_dispatches_in_flight_while_running(self):
        d = tracked_mkdtemp()
        w = os.path.join(d, WORK_DIR, "stg")
        os.makedirs(w)
        c = types.SimpleNamespace(w=w, dir=d, stage="stg", log=os.path.join(w, ORCH_LOG), tasks=lambda: {})
        seen = []

        def fake_run(_c, dd):
            seen.append(util.live_dispatch_ids(w))
            return dd, {"result": ""}, {}

        ds = [{"id": "a1", "agent": "script", "model": None, "prompt": ""}]
        with (
            mock.patch.object(driver, "safe_run_one", side_effect=fake_run),
            mock.patch.object(driver.gate_workers, "env", return_value={}),
            mock.patch.object(driver.metrics, "session_line"),
            mock.patch.object(driver.metrics, "wave_line"),
            mock.patch.object(driver.claude, "kill_on_signal", return_value=contextlib.nullcontext()),
        ):
            driver.do_wave(c, ds)
        self.assertEqual(seen, [frozenset({"a1"})])
        self.assertEqual(util.live_dispatch_ids(w), frozenset())


class RunningDispatchWaitTest(unittest.TestCase):
    def test_after_last_waits_for_a_running_dispatch(self):
        a = Run(dir="x", stage="stg", in_flight=frozenset({"a1"}))
        last = {**dispatch("a1", "task-1"), "agent": "dev"}
        act = steps._after_last(a, {"id": "task-1"}, [last], 1, None, last)
        self.assertEqual(act["action"], "wait")
        self.assertNotIn("never reported", act["message"])

    def test_after_last_asks_when_the_dispatch_is_not_running(self):
        a = Run(dir="x", stage="stg")
        last = {**dispatch("a1", "task-1"), "agent": "dev"}
        act = steps._after_last(a, {"id": "task-1"}, [last], 1, None, last)
        self.assertEqual(act["action"], "ask_main")
        self.assertIn("never reported", act["message"])

    def test_research_waits_for_a_running_dispatch(self):
        a = Run(dir="x", stage="stg", in_flight=frozenset({"a1"}))
        last = {**dispatch("a1", "task-1", role=SCOUT), "agent": SCOUT}
        act = next_research(a, {"id": "task-1"}, [last], 1, None, None)
        self.assertEqual(act["action"], "wait")
        self.assertNotIn("never reported", act["message"])

    def test_research_asks_when_the_dispatch_is_not_running(self):
        a = Run(dir="x", stage="stg")
        last = {**dispatch("a1", "task-1", role=SCOUT), "agent": SCOUT}
        act = next_research(a, {"id": "task-1"}, [last], 1, None, None)
        self.assertEqual(act["action"], "ask_main")
        self.assertIn("never reported", act["message"])


class OrderTest(unittest.TestCase):
    def test_batch_merge_comes_before_any_dispatch(self):
        a = Run(dir=tracked_mkdtemp(), stage="stg")
        merge = {"action": "dispatch", "dispatches": [{"role": "merge", "task": "merge-x"}]}
        with (
            mock.patch.object(graph, "_legacy_tail", return_value=None),
            mock.patch.object(graph, "_job_gone_ids", return_value=set()),
            mock.patch.object(graph, "readiness_state", return_value=None),
            mock.patch.object(graph, "batch_action", return_value=merge),
            mock.patch.object(graph, "_batch_dispatch") as batch_dispatch,
        ):
            r = graph._run_waves(a, [], [{"id": "task-1"}], {"merge": True}, 1)
        self.assertIs(r, merge)
        batch_dispatch.assert_not_called()

    def test_dispatch_follows_when_no_batch_merge_is_open(self):
        a = Run(dir=tracked_mkdtemp(), stage="stg")
        started = {"action": "dispatch", "dispatches": [{"role": "dev", "task": "task-1"}]}
        with (
            mock.patch.object(graph, "_legacy_tail", return_value=None),
            mock.patch.object(graph, "_job_gone_ids", return_value=set()),
            mock.patch.object(graph, "readiness_state", return_value=None),
            mock.patch.object(graph, "batch_action", return_value=None),
            mock.patch.object(graph, "_batch_dispatch", return_value=started) as batch_dispatch,
        ):
            r = graph._run_waves(a, [], [{"id": "task-1"}], {"merge": True}, 1)
        self.assertIs(r, started)
        batch_dispatch.assert_called_once()

    def test_next_step_of_a_started_task_comes_before_a_new_start(self):
        a = Run(dir=tracked_mkdtemp(), stage="stg")
        tasks = [{"id": "task-1"}, {"id": "task-2"}]
        st = types.SimpleNamespace(
            started={"task-1"},
            skipped=set(),
            merged=set(),
            graph=[types.SimpleNamespace(id="task-1"), types.SimpleNamespace(id="task-2")],
        )

        def fake_next(_a, task, _mine, rid):
            return {"action": "dispatch", "id": rid, "task": task["id"], "role": "dev"}

        def fake_startable(_graph, _started, _merged, _modes, room):
            return ["task-2"][:room]

        with (
            mock.patch.object(graph_batch, "state", return_value=st),
            mock.patch.object(graph_batch, "project", return_value={MAX_PARALLEL_TASKS_KEY: 4}),
            mock.patch.object(graph_batch, "next_step", side_effect=fake_next),
            mock.patch.object(graph_batch, "task_path_modes", return_value=set()),
            mock.patch.object(graph_batch, "startable", side_effect=fake_startable),
        ):
            batch = graph_batch.dispatch_batch(a, [], tasks, {"merge": False}, 1, set())
        self.assertEqual([s["task"] for s in batch.dispatches], ["task-1", "task-2"])


class BatchGateTest(unittest.TestCase):
    def _batch_action(self, role, in_flight):
        a = Run(dir=tracked_mkdtemp(), stage="stg", in_flight=frozenset(in_flight))
        evs = [dispatch("a1", "task-1", role=role)]
        with (
            mock.patch.object(graph_batch, "project", side_effect=worktree_project),
            mock.patch.object(graph_batch_merge, "pending_tasks", return_value=["task-1"]),
            mock.patch.object(graph_batch_merge, "_batch_tail", return_value=None) as batch_tail,
        ):
            r = graph_batch_merge.batch_action(a, evs, [{"id": "task-1"}], {"merge": True}, None, 1)
        return r, batch_tail

    def test_new_batch_waits_while_a_main_checkout_step_runs(self):
        r, batch_tail = self._batch_action(SCOUT, {"a1"})
        self.assertIsNone(r)
        batch_tail.assert_not_called()

    def test_new_batch_starts_when_no_main_checkout_step_runs(self):
        _r, batch_tail = self._batch_action("dev", {"a1"})
        batch_tail.assert_called_once()


class RecoverInFlightTest(unittest.TestCase):
    def test_in_flight_file_is_cleared_when_no_dispatch_is_open(self):
        d = tracked_mkdtemp()
        w = os.path.join(d, WORK_DIR, "stg")
        os.makedirs(w)
        log = os.path.join(w, ORCH_LOG)
        util.write_text(log, "")
        util.write_live_dispatch_ids(w, ["a1"])  # the dead driver left a1 in flight
        self.assertEqual(cli_wave_recover.recover_unreported(types.SimpleNamespace(w=w, log=log)), 0)
        self.assertEqual(util.live_dispatch_ids(w), frozenset())


class DeadDriverInFlightTest(unittest.TestCase):
    def test_in_flight_ids_of_a_dead_driver_are_ignored(self):
        w = tracked_mkdtemp()
        with subprocess.Popen([sys.executable, "-c", ""]) as gone:
            gone.wait()
        with mock.patch.object(util.os, "getpid", return_value=gone.pid):
            util.write_live_dispatch_ids(w, ["a1"])
        self.assertEqual(util.live_dispatch_ids(w), frozenset())


class DecisionValueTest(unittest.TestCase):
    def test_cmd_next_returns_the_decision_from_next_decision(self):
        d = tracked_mkdtemp()
        w = os.path.join(d, WORK_DIR, "stg")
        os.makedirs(w)
        util.write_text(os.path.join(w, ORCH_LOG), "")
        act = {"action": "wait", "message": "m"}
        a = types.SimpleNamespace(dir=d, stage="stg")
        with (
            mock.patch.object(cli_orch, "warm_index"),
            mock.patch.object(cli_orch, "plan_check_ask", return_value=None),
            mock.patch.object(cli_orch, "take_request", return_value=act),
            mock.patch.object(cli_orch, "jprint"),
        ):
            self.assertEqual(cli_orch.cmd_next(a), act)

    def test_orch_inproc_next_is_not_corrupted_by_a_print_from_another_thread(self):
        d = tracked_mkdtemp()
        w = os.path.join(d, WORK_DIR, "stg")
        os.makedirs(w)
        util.append_event(os.path.join(w, ORCH_LOG), dispatch("a1", "alpha"))
        util.write_live_dispatch_ids(w, ["a1"])  # a1 runs: next answers wait

        def stray_print(*_a, **_k):
            t = threading.Thread(target=print, args=("stray line from another thread",))
            t.start()
            t.join()

        with mock.patch.object(cli_orch, "warm_index", side_effect=stray_print):
            act = driver.orch_inproc("next", "stg", d)
        self.assertEqual(act["action"], "wait")
        self.assertNotIn("never reported", act["message"])


if __name__ == "__main__":
    unittest.main()
