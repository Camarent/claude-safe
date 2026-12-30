"""Slot scheduler: a running step is waited for (not lost), the decision answers wait while something runs, the task cap counts running steps, and main-checkout steps keep clear of a merge batch."""

import contextlib
import os
import signal
import subprocess
import sys
import threading
import types
import unittest
from concurrent.futures import Future

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from unittest import mock

from pipeline import (
    claude,
    claude_proc,
    cli_orch,
    cli_wave,
    cli_wave_recover,
    driver,
    gate_workers,
    graph,
    graph_batch,
    graph_batch_merge,
    steps,
    steps_phase,
    util,
)
from pipeline.configuration import BLOCKED, EV_DISPATCH, MAX_PARALLEL_TASKS_DEFAULT, MAX_PARALLEL_TASKS_KEY, ORCH_LOG, SCOUT, WEB_TESTER, WORK_DIR
from pipeline.ctx import Ctx
from pipeline.run import Run
from pipeline.steps_research import next_research
from tests.support.graph_units import NOFLAGS, Base, ev, passed
from tests.support.tmpdirs import tracked_mkdtemp

FIRST_TASK_ID = "task-1"
SECOND_TASK_ID = "task-2"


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
        self.assertEqual(steps_phase._phase_step(a, evs, st), ("wait", ""))

    def test_unreported_parallel_step_not_running_still_asks(self):
        st = {"id": "s1", "agent": "reviewer", "ok": ["PASS"]}
        evs = [dispatch("a1", "s1")]
        a = Run(dir="x", stage="stg")
        self.assertEqual((steps_phase._phase_step(a, evs, st) or ("none", ""))[0], "ask")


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
        self.assertEqual([s["task"] for s in batch.dispatches], [SECOND_TASK_ID])

    def test_wait_answer_is_not_an_ask(self):
        batch = graph_batch.Batch()
        a = Run(dir=tracked_mkdtemp(), stage="stg")
        with mock.patch.object(graph_batch, "next_step", return_value={"action": "wait"}):
            graph_batch._take(batch, a, [], {"id": "task-1"}, 1)
        self.assertEqual((batch.dispatches, batch.asks), ([], []))


class PoolSizeTest(unittest.TestCase):
    def test_pool_size_is_the_task_cap_plus_one(self):
        c = types.SimpleNamespace(dir="x")
        with mock.patch.object(driver, "project", return_value={MAX_PARALLEL_TASKS_KEY: 6}):
            self.assertEqual(driver._pool_size(c), 7)

    def test_pool_size_without_the_setting_is_the_default_cap_plus_one(self):
        c = types.SimpleNamespace(dir="x")
        with mock.patch.object(driver, "project", return_value={}):
            self.assertEqual(driver._pool_size(c), MAX_PARALLEL_TASKS_DEFAULT + 1)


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

    def test_run_slots_marks_its_dispatches_in_flight_while_running(self):
        d = tracked_mkdtemp()
        w = os.path.join(d, WORK_DIR, "stg")
        os.makedirs(w)
        c = types.SimpleNamespace(w=w, dir=d, stage="stg", log=os.path.join(w, ORCH_LOG), tasks=lambda: {})
        seen = []

        def fake_run(_c, dd, _workers):
            seen.append(util.live_dispatch_ids(w))
            return dd, {"result": ""}, {}

        ds = [{"id": "a1", "agent": "script", "model": None, "prompt": ""}]
        decisions = iter([{"action": "dispatch", "dispatches": ds}])
        with (
            mock.patch.object(driver, "safe_run_one", side_effect=fake_run),
            mock.patch.object(driver.metrics, "session_line"),
        ):
            driver.run_slots(c, ask=lambda: next(decisions, {"action": "done", "message": ""}), admit=lambda _d: None)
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
    def test_batch_merge_comes_first_and_ready_tasks_start_beside_it(self):
        a = Run(dir=tracked_mkdtemp(), stage="stg")
        merge: dict = {"action": "dispatch", "dispatches": [{"id": "a1", "role": "merge", "task": "merge-x"}]}
        start = graph_batch.Batch(dispatches=[{"id": "a2", "role": "dev", "task": "task-1"}])
        with (
            mock.patch.object(graph, "_legacy_tail", return_value=None),
            mock.patch.object(graph, "_job_gone_ids", return_value=set()),
            mock.patch.object(graph, "readiness_state", return_value=None),
            mock.patch.object(graph, "batch_action", return_value=merge),
            mock.patch.object(graph, "dispatch_batch", return_value=start) as batch,
            mock.patch.object(graph, "_batch_dispatch") as batch_dispatch,
        ):
            r = graph._run_waves(a, [], [{"id": "task-1"}], {"merge": True}, 1)
        self.assertEqual(r, {"action": "dispatch", "dispatches": merge["dispatches"] + start.dispatches})
        self.assertEqual(batch.call_args.args[4], 2)  # the merge step took id a1: the starts number after it
        self.assertTrue(batch.call_args.kwargs["hold_main"])
        batch_dispatch.assert_not_called()

    def test_merge_in_flight_lets_ready_tasks_start(self):
        a = Run(dir=tracked_mkdtemp(), stage="stg")
        start = graph_batch.Batch(dispatches=[{"id": "a2", "role": "dev", "task": "task-1"}])
        with (
            mock.patch.object(graph, "_legacy_tail", return_value=None),
            mock.patch.object(graph, "_job_gone_ids", return_value=set()),
            mock.patch.object(graph, "readiness_state", return_value=None),
            mock.patch.object(graph, "batch_action", return_value={"action": "wait", "message": "running"}),
            mock.patch.object(graph, "dispatch_batch", return_value=start) as batch,
            mock.patch.object(graph, "_batch_dispatch") as batch_dispatch,
        ):
            r = graph._run_waves(a, [], [{"id": "task-1"}], {"merge": True}, 1)
        self.assertEqual(r, {"action": "dispatch", "dispatches": start.dispatches})
        self.assertTrue(batch.call_args.kwargs["hold_main"])
        batch_dispatch.assert_not_called()

    def test_merge_in_flight_with_nothing_to_start_keeps_the_wait(self):
        a = Run(dir=tracked_mkdtemp(), stage="stg")
        wait = {"action": "wait", "message": "running"}
        with (
            mock.patch.object(graph, "_legacy_tail", return_value=None),
            mock.patch.object(graph, "_job_gone_ids", return_value=set()),
            mock.patch.object(graph, "readiness_state", return_value=None),
            mock.patch.object(graph, "batch_action", return_value=wait),
            mock.patch.object(graph, "dispatch_batch", return_value=graph_batch.Batch()),
        ):
            r = graph._run_waves(a, [], [{"id": "task-1"}], {"merge": True}, 1)
        self.assertIs(r, wait)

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
        self.assertEqual([s["task"] for s in batch.dispatches], [FIRST_TASK_ID, SECOND_TASK_ID])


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


class MergeBesideStartTest(Base):
    """graph.decide on a new-form plan: a merge batch's step runs while a ready task starts beside it."""

    def test_ready_task_starts_while_the_batch_merge_runs(self):
        (self.w / "TASKS.md").write_text(
            "Graph: depends\n- task-1 first\n- task-2 second\n- task-3 third\n\nflags: " + NOFLAGS + "\nPRE-APPROVED: master merge\n",
            encoding="utf-8",
        )
        self.log(*passed("task-1", "a1"), *passed("task-2", "a3"), ev("dispatch", "merge-b1", id="m1", agent="merger", role="merger", model="haiku"))
        a = Run.of(self.a).at(in_flight=frozenset({"m1"}))  # the merge step m1 runs now
        r = graph.decide(a)
        self.assertEqual(r["action"], "dispatch", r)
        self.assertEqual([d["task"] for d in r["dispatches"]], ["task-3"])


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


class VirtualClock:
    """Virtual time for run_slots: nothing sleeps, the fake pool's wait moves the clock to the next finish."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class FakePool:
    """Pool stand-in on the virtual clock: a step's fn runs at submit and its future ends at now + the step's duration."""

    def __init__(self, clock, durations):
        self.clock = clock
        self.durations = durations
        self.starts = []  # (step id, virtual start time, the workers env it got)
        self.ends = {}  # future -> (virtual end time, result, exception)

    def submit(self, fn, c, d, workers):
        self.starts.append((d["id"], self.clock.now, workers))
        try:
            result, exc = fn(c, d, workers), None
        except Exception as e:  # noqa: BLE001  # KEEP: the fake pool keeps what the real pool keeps: the exception on the future
            result, exc = None, e
        f: Future = Future()
        self.ends[f] = (self.clock.now + self.durations[d["id"]], result, exc)
        return f

    def wait(self, fs, return_when=None):
        """The real wait's shape: moves the clock to the first finish -> (futures ended then, the rest)."""
        first = min(self.ends[f][0] for f in fs)
        self.clock.now = first
        done = {f for f in fs if self.ends[f][0] == first}
        for f in done:
            _end, result, exc = self.ends[f]
            if exc is None:
                f.set_result(result)
            else:
                f.set_exception(exc)
        return done, set(fs) - done


def _step_ok(_c, d, _workers):  # the safe_run_one stand-in: a finished step, no session
    return d, claude.usage({}), {"verdict": "PASS"}


def _dispatches(*ids, model="sonnet"):
    return {"action": "dispatch", "dispatches": [{"id": i, "task": i, "agent": "dev", "model": model, "prompt": ""} for i in ids]}


@contextlib.contextmanager
def _slot_env(step=_step_ok):
    """A run context on a temp stage dir, the step stand-in and the metrics writers patched: -> (ctx, the session_line mock)."""
    d = tracked_mkdtemp()
    c = types.SimpleNamespace(w=d, dir=d, stage="stg", tasks=lambda: {}, wave=0, disp=0, sessions=0, cost=0.0, limit=0)
    with (
        mock.patch.object(driver, "safe_run_one", new=step),
        mock.patch.object(driver.metrics, "session_line") as session,
    ):
        yield c, session


def _recorded(session):
    return [call.args[1] for call in session.call_args_list]


class SlotLoopTest(unittest.TestCase):
    def test_dependent_of_a_short_step_starts_before_the_slow_one_ends(self):  # C1
        clock = VirtualClock()
        pool = FakePool(clock, {"slow": 10, "short": 1, "short2": 1, "dep": 1})
        with _slot_env() as (c, session):

            def ask():
                started = [s[0] for s in pool.starts]
                if not started:
                    return _dispatches("slow", "short", "short2")
                if "dep" not in started and "short" in _recorded(session):
                    return _dispatches("dep")
                if len(_recorded(session)) == 4:
                    return {"action": "done", "message": "all"}
                return {"action": "wait", "message": ""}

            act = driver.run_slots(c, ask=ask, admit=lambda _d: None, pool=pool, wait=pool.wait)
        starts = {s[0]: s[1] for s in pool.starts}
        self.assertEqual(act["action"], "done")
        self.assertEqual(starts["dep"], 1)
        self.assertLess(starts["dep"], 10)

    def test_a_step_started_after_the_loop_began_is_recorded_with_its_task(self):
        """The session row names the task and its type: the log gets the dispatch only when the decision is made, after the loop began."""
        d = tracked_mkdtemp()
        c = Ctx(types.SimpleNamespace(dir=d, stage="stg"))
        os.makedirs(c.w)
        for tid in ("task-1", "task-2"):
            with open(os.path.join(c.w, f"{tid}.md"), "w", encoding="utf-8") as fh:
                fh.write("# t\nType: report\n")
        pool = FakePool(VirtualClock(), {"a1": 1, "a2": 1})

        def ask():
            n = len(pool.starts) + 1
            if n > 2:
                return {"action": "done", "message": "all"}
            util.append_event(c.log, {"ev": "dispatch", "id": f"a{n}", "task": f"task-{n}", "agent": "dev", "model": "haiku"})
            return _dispatches(f"a{n}")

        with mock.patch.object(driver, "safe_run_one", new=_step_ok):
            driver.run_slots(c, ask=ask, admit=lambda _d: None, pool=pool, wait=pool.wait)
        rows = [r for r in util.read_jsonl(c.metrics) if r["ev"] == "session"]
        self.assertEqual([(r["task"], r.get("task_type")) for r in rows], [("task-1", "report"), ("task-2", "report")])

    def test_an_auditor_row_names_its_dispatch_step(self):
        """A stage-level step has no task file, but its dispatch names a step: the session row must name it too."""
        d = tracked_mkdtemp()
        c = Ctx(types.SimpleNamespace(dir=d, stage="stg"))
        os.makedirs(c.w)
        pool = FakePool(VirtualClock(), {"a1": 1})

        def ask():
            if pool.starts:
                return {"action": "done", "message": "all"}
            util.append_event(c.log, {"ev": "dispatch", "id": "a1", "task": "audit-sec", "agent": "sec-auditor", "model": "sonnet"})
            return _dispatches("a1")

        with mock.patch.object(driver, "safe_run_one", new=_step_ok):
            driver.run_slots(c, ask=ask, admit=lambda _d: None, pool=pool, wait=pool.wait)
        self.assertEqual([r["task"] for r in util.read_jsonl(c.metrics) if r["ev"] == "session"], ["audit-sec"])

    def test_a_limit_stops_new_starts_and_lets_the_running_step_end(self):  # C2
        clock = VirtualClock()
        pool = FakePool(clock, {"dev1": 3, "dev2": 1})
        calls = []
        with _slot_env() as (c, session):
            a = types.SimpleNamespace(max_dispatches=1, max_sessions=100, max_budget_usd=None, dir=c.dir, stage="stg")

            def ask():
                calls.append(1)
                return _dispatches("dev1", "dev2")

            act = driver.run_slots(c, ask=ask, admit=cli_wave.admit_start(a, c), pool=pool, wait=pool.wait)
            recorded = _recorded(session)
        self.assertEqual([s[0] for s in pool.starts], ["dev1"])  # dev2 is over the limit: never started
        self.assertEqual(recorded, ["dev1"])  # the running step ended and was recorded
        self.assertEqual(act["action"], "limit")
        self.assertTrue(act["message"].startswith("limit:"))
        self.assertEqual(len(calls), 1)  # no new decision after the limit
        self.assertEqual(c.disp, 1)  # the step in flight counted against the limit

    def test_each_heavy_start_of_one_batch_counts_against_the_dispatch_cap(self):  # C2: no wave counting; a batch counts per heavy start
        clock = VirtualClock()
        pool = FakePool(clock, {"h1": 1, "h2": 1, "h3": 1, "h4": 1})
        replies = [_dispatches("h1", "h2", "h3"), _dispatches("h4")]
        batch: dict = {}
        with _slot_env() as (c, _session):
            a = types.SimpleNamespace(max_dispatches=2, max_sessions=100, max_budget_usd=None, dir=c.dir, stage="stg")
            with (
                mock.patch.object(driver, "orch_inproc", side_effect=lambda *_a: replies.pop(0)),
                mock.patch.object(cli_wave.progress, "status_line", return_value=""),
            ):
                act = driver.run_slots(c, ask=lambda: cli_wave._ask(a, c, batch), admit=cli_wave.admit_start(a, c, batch), pool=pool, wait=pool.wait)
        self.assertEqual([s[0] for s in pool.starts], ["h1", "h2"])  # the cap of 2 stops the third heavy start of the batch
        self.assertEqual(act["action"], "limit")
        self.assertIn("--max-dispatches", act["message"])
        self.assertEqual(c.disp, 2)

    def test_each_start_gets_the_cpu_share_of_the_steps_running_then(self):  # C3
        clock = VirtualClock()
        pool = FakePool(clock, {"s1": 10, "s0": 1, "s2": 1})

        def ask():
            started = [s[0] for s in pool.starts]
            if not started:
                return _dispatches("s1", "s0")
            if "s2" not in started and "s0" in _recorded(session):
                return _dispatches("s2")
            if len(_recorded(session)) == 3:
                return {"action": "done", "message": ""}
            return {"action": "wait", "message": ""}

        with mock.patch.object(gate_workers.os, "cpu_count", return_value=4), _slot_env() as (c, session):
            driver.run_slots(c, ask=ask, admit=lambda _d: None, pool=pool, wait=pool.wait)
        shares = {s[0]: s[2] for s in pool.starts}
        self.assertEqual(shares["s1"], gate_workers.env(2, 4))  # first start of the batch s1+s0: 4 // 2
        self.assertEqual(shares["s0"], gate_workers.env(2, 4))  # with s1: 4 // 2
        self.assertEqual(shares["s2"], gate_workers.env(2, 4))  # s1 still running: 4 // 2

    def test_stop_signal_is_handled_on_the_main_thread_during_the_loop(self):  # C4
        clock = VirtualClock()
        pool = FakePool(clock, {"slow": 10})
        original = signal.getsignal(signal.SIGTERM)
        inside = []
        with _slot_env() as (c, _session):

            def ask():
                inside.append(signal.getsignal(signal.SIGTERM))
                return _dispatches("slow") if len(inside) == 1 else {"action": "done", "message": ""}

            driver.run_slots(c, ask=ask, admit=lambda _d: None, pool=pool, wait=pool.wait)
        self.assertNotEqual(inside[0], original)  # the coordinator installed its stop handler
        self.assertEqual(signal.getsignal(signal.SIGTERM), original)  # and restored it when the loop ended

    def test_stop_signal_kills_the_running_sessions_and_exits(self):  # C4
        clock = VirtualClock()
        pool = FakePool(clock, {"slow": 10})

        def wait_then_stop(fs, return_when=None):
            os.kill(os.getpid(), signal.SIGTERM)  # the handler runs here, on the main thread
            return pool.wait(fs, return_when)

        with _slot_env() as (c, _session), mock.patch.object(claude_proc, "kill_all") as kill_all, self.assertRaises(SystemExit):
            driver.run_slots(c, ask=lambda: _dispatches("slow"), admit=lambda _d: None, pool=pool, wait=wait_then_stop)
        kill_all.assert_called()

    def test_a_step_that_raises_is_recorded_and_the_others_go_on(self):  # C5
        clock = VirtualClock()
        pool = FakePool(clock, {"bad": 1, "ok1": 2, "ok2": 2})

        def step(_c, d, _workers):
            if d["id"] == "bad":
                raise RuntimeError("boom")
            return _step_ok(_c, d, _workers)

        with _slot_env(step=step) as (c, session):

            def ask():
                if not pool.starts:
                    return _dispatches("bad", "ok1", "ok2")
                if len(_recorded(session)) == 3:
                    return {"action": "done", "message": ""}
                return {"action": "wait", "message": ""}

            act = driver.run_slots(c, ask=ask, admit=lambda _d: None, pool=pool, wait=pool.wait)
        self.assertEqual(act["action"], "done")
        self.assertEqual(sorted(_recorded(session)), ["bad", "ok1", "ok2"])
        bad = next(call for call in session.call_args_list if call.args[1] == "bad")
        self.assertEqual(bad.args[5], BLOCKED)
        self.assertTrue(bad.args[4]["error"])


class LoopExitCodeTest(unittest.TestCase):
    def _exit(self, act):
        d = tracked_mkdtemp()
        c = types.SimpleNamespace(
            w=d,
            dir=d,
            stage="stg",
            log=os.path.join(d, "orch.jsonl"),
            metrics=os.path.join(d, "metrics.jsonl"),
            tasks=lambda: {},
            wave=0,
            disp=0,
            sessions=0,
            cost=0.0,
            limit=0,
        )
        a = types.SimpleNamespace(stage="stg", dir=d, max_budget_usd=None, max_dispatches=None, max_sessions=None)
        with (
            mock.patch.object(driver, "run_slots", return_value=act),
            mock.patch.object(cli_wave, "_LiveEvents"),
            mock.patch.object(cli_wave.metrics, "total_line"),
            mock.patch.object(cli_wave, "_blocked", return_value=7) as blocked,
        ):
            return cli_wave.run_loop(a, c), blocked

    def test_done_exits_zero(self):  # C6
        code, blocked = self._exit({"action": "done", "message": "m"})
        self.assertEqual(code, 0)
        blocked.assert_not_called()

    def test_ask_main_goes_to_the_block_path(self):  # C6
        code, blocked = self._exit({"action": "ask_main", "message": "m"})
        self.assertEqual(code, 7)
        self.assertEqual(blocked.call_args.args[2]["action"], "ask_main")

    def test_limit_exits_with_the_limit_code(self):  # C6
        code, _blocked = self._exit({"action": "limit", "message": "limit: x"})
        self.assertEqual(code, cli_wave.EXIT_LIMIT)


if __name__ == "__main__":
    unittest.main()
