"""Schedule replay: the real slot loop (driver.run_slots) on a virtual clock with fake sessions.

Steps come from a recorded orch.jsonl: only the step id, the task id and the duration are copied (steps_from_log).
A step waits for the previous step of its own task (chain_deps): the log holds no other edges, so the replay
is an approximation of the recorded graph. Two rules run on the same steps: the slot rule (a finished step frees
its slot) and the old round rule (start a set, wait for all of it). Nothing sleeps: the clock moves to each finish.
"""

import contextlib
import os
import types
from concurrent.futures import Future
from unittest import mock

from pipeline import claude, driver, metrics
from pipeline.configuration import EV_DISPATCH, EV_REPORT, MAX_PARALLEL_TASKS_DEFAULT
from pipeline.util import read_jsonl
from tests.support.tmpdirs import tracked_mkdtemp


def steps_from_log(log_path: str) -> list[dict] | None:
    """-> [{"id", "task", "seconds"}] in dispatch order, from an orch.jsonl; a dispatch with no report is left out.
    Only these three fields are copied from the log. None when the log file is missing."""
    if not os.path.isfile(log_path):
        return None
    by_id: dict = {}
    for e in read_jsonl(log_path):
        t = e.get("t")
        if not isinstance(t, (int, float)):
            continue
        if e.get("ev") == EV_DISPATCH:
            by_id.setdefault(e.get("id"), {"id": e.get("id"), "task": e.get("task"), "start": t})
        elif e.get("ev") == EV_REPORT and e.get("id") in by_id and "end" not in by_id[e["id"]]:
            by_id[e["id"]]["end"] = t
    return [{"id": s["id"], "task": s["task"], "seconds": s["end"] - s["start"]} for s in by_id.values() if "end" in s and s["end"] >= s["start"]]


def chain_deps(steps: list[dict]) -> dict:
    """-> {step id: id of the previous step of the same task, or None}."""
    last: dict = {}
    deps: dict = {}
    for s in steps:
        deps[s["id"]] = last.get(s["task"])
        last[s["task"]] = s["id"]
    return deps


class VirtualClock:
    """Virtual time: nothing sleeps; the pool moves `now` to each finish."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class VirtualPool:
    """Pool stand-in: a step's fn runs at submit and ends at now + its seconds. `wait` moves the clock to the first
    finish (the slot rule) or to the last finish of the set (round_rule: the old rule, wait for all)."""

    def __init__(self, clock: VirtualClock, seconds: dict, *, round_rule: bool):
        self.clock = clock
        self.seconds = seconds
        self.round_rule = round_rule
        self.started: list = []  # step ids in start order
        self.finished: set = set()
        self.spans: list = []  # (step id, virtual start, virtual end) in finish order
        self._ends: dict = {}  # future -> (step id, virtual start, virtual end)

    def in_flight(self) -> list:
        return [i for i in self.started if i not in self.finished]

    def submit(self, fn, c, d, workers):
        self.started.append(d["id"])
        start = self.clock.now
        f: Future = Future()
        f.set_result(fn(c, d, workers))
        self._ends[f] = (d["id"], start, start + self.seconds[d["id"]])
        return f

    def wait(self, fs, return_when=None):
        """The real wait's shape: -> (finished futures, the rest); the clock moves to the finish it stops at."""
        ends = [self._ends[f][2] for f in fs]
        now = max(ends) if self.round_rule else min(ends)
        self.clock.now = now
        done = {f for f in fs if self._ends[f][2] <= now}
        for f in done:
            step_id, start, end = self._ends.pop(f)
            self.finished.add(step_id)
            self.spans.append((step_id, start, end))
        return done, set(fs) - done


STAND_IN_AGENT = "dev"  # agent name of every replayed dispatch; the replay never runs a session
STAND_IN_MODEL = "sonnet"  # model name of every replayed dispatch; the replay never runs a session
USAGE = "usage: schedule_replay ORCH_LOG [SLOTS]"


def _step_done(_c, d, _workers):  # the safe_run_one stand-in: a finished step, no session
    return d, claude.usage({}), {"verdict": "PASS"}


def _ask(pool: VirtualPool, steps: list[dict], deps: dict, slots: int):
    """The decision of the replay: the next steps whose previous step of the task has finished, up to the free slots."""

    def ask() -> dict:
        if len(pool.finished) == len(steps):
            return {"action": "done", "message": "all steps finished"}
        in_flight = pool.in_flight()
        ready = [s for s in steps if s["id"] not in pool.started and (deps[s["id"]] is None or deps[s["id"]] in pool.finished)]
        start = ready[: slots - len(in_flight)]
        if not start:
            if not in_flight:
                raise RuntimeError("replay stuck: no step ready and none running; check the chain of the steps")
            return {"action": "wait", "message": ""}
        return {
            "action": "dispatch",
            "dispatches": [{"id": s["id"], "task": s["task"], "agent": STAND_IN_AGENT, "model": STAND_IN_MODEL, "prompt": ""} for s in start],
        }

    return ask


@contextlib.contextmanager
def _run_context():
    """A run context on a temp stage dir; the step stand-in and the metrics writers are patched."""
    d = tracked_mkdtemp()
    c = types.SimpleNamespace(w=d, dir=d, stage="stg", tasks=lambda: {}, wave=0, disp=0, sessions=0, mwave=0, cost=0.0, limit=0)
    with contextlib.ExitStack() as stack:
        stack.enter_context(mock.patch.object(driver, "safe_run_one", new=_step_done))
        stack.enter_context(mock.patch.object(driver.metrics, "session_line"))
        stack.enter_context(mock.patch.object(driver.metrics, "wave_line"))
        yield c


def replay(steps: list[dict], slots: int, *, round_rule: bool) -> tuple[float, float]:
    """-> (wall seconds, busy average) of the steps run by the real run_slots with `slots` slots.
    round_rule: the old rule, a set of steps starts and the next set waits for all of it."""
    clock = VirtualClock()
    pool = VirtualPool(clock, {s["id"]: s["seconds"] for s in steps}, round_rule=round_rule)
    with _run_context() as c:
        driver.run_slots(
            c,
            ask=_ask(pool, steps, chain_deps(steps), slots),
            admit=lambda _d: None,
            pool=pool,
            wait=pool.wait,
            clock=clock,
        )
    events = [{"ev": EV_DISPATCH, "id": i, "t": s} for i, s, _e in pool.spans]
    events += [{"ev": EV_REPORT, "id": i, "t": e} for i, _s, e in pool.spans]
    return metrics.busy_report(events)


def main(argv: list[str]) -> int:
    """`ORCH_LOG [SLOTS]`: prints wall and busy average of a recorded stage under both rules. 1 when the log is missing."""
    if len(argv) < 2:
        print(USAGE)
        return 1
    log_path = argv[1]
    steps = steps_from_log(log_path)
    if steps is None:
        print(f"not recoverable: no event log at {log_path}")
        return 1
    slots = int(argv[2]) if len(argv) > 2 else MAX_PARALLEL_TASKS_DEFAULT
    print(f"steps={len(steps)} slots={slots}")
    for name, round_rule in (("slot rule", False), ("round rule", True)):
        wall, busy = replay(steps, slots, round_rule=round_rule)
        print(f"{name}: wall={wall / 60:.1f} min busy_average={busy:.2f}")
    return 0
