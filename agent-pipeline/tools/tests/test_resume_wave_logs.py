"""Resume over old-form logs: a synthetic TASKS.md and orch.jsonl, one per case, each driven to `done` with fake sessions.

The asserts hold for the engine as it is and must stay green after the scheduler change: no finished step is dispatched again,
and the run ends at `done`. They read step ids and the final action, not round grouping or the ids of new merges.
"""

import json
import os
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from orch_harness import PhaseHarness, start_index_patch, stop_index_patch

MAX_CALLS = 200  # bound on `next` calls for one case: a run that never reaches `done` fails instead of looping
TASKS_MD = (
    "| task | what | owner | price | review |\n"
    "|---|---|---|---|---|\n"
    "| task-1 | a | dev | 1 | wave 1, haiku |\n"
    "| task-2 | b | dev | 1 | wave 1, haiku |\n"
    "| task-3 | c | dev | 1 | wave 2, haiku |\n"
    "| task-4 | d | dev | 1 | wave 2, haiku |\n"
    "\n## Graph\nwave 1: task-1, task-2\nwave 2: task-3, task-4\nflags: no-retro\n"
)
VERDICTS = {"reviewer": "PASS", "tester": "PASS", "web-tester": "PASS", "arch-auditor": "CLEAN", "sec-auditor": "CLEAN", "ux-reviewer": "CLEAN"}
PASSING = ("DONE", "PASS", "CLEAN")  # verdicts that finish a step
VERDICT_LINE = "VERDICT: {}"
UNREPORTED_RE = re.compile(r"dispatch (\S+) was never reported")  # the message `next` gives for an open dispatch


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


class Log:
    """Builds the old-form event list: one dispatch per step, its report with the same id."""

    def __init__(self):
        self.evs = []
        self.n = 0

    def step(self, task, role, verdict=None, agent=None, model: str | None = "haiku", **extra):
        self.n += 1
        sid = f"a{self.n}"
        self.evs.append({"ev": "dispatch", "id": sid, "task": task, "role": role, "agent": agent or role, "model": model, **extra})
        if verdict is not None:
            self.evs.append({"ev": "report", "id": sid, "task": task, "role": role, "verdict": verdict, "file": f"/r/{sid}.md", "t": 1})
        return sid

    def passed(self, task):
        """A task whose dev is DONE and whose reviewer is PASS."""
        self.step(task, "dev", "DONE")
        self.step(task, "reviewer", "PASS")

    def merged(self, wave):
        self.step(f"merge-w{wave}", "merger", "DONE")


FINISHED_WAVE_ONE = {("task-1", "dev"), ("task-1", "reviewer"), ("task-2", "dev"), ("task-2", "reviewer")}
FINISHED_WAVE_TWO = {("task-3", "dev"), ("task-3", "reviewer"), ("task-4", "dev"), ("task-4", "reviewer")}


class ResumeOldLogsTest(PhaseHarness, unittest.TestCase):
    def write_stage(self, evs):
        Path(self.d, ".work/s/TASKS.md").write_text(TASKS_MD, encoding="utf-8")
        for tid in ("task-1", "task-2", "task-3", "task-4"):
            self.write_task_md(tid)
        Path(self.d, ".work/s/orch.jsonl").write_text("".join(json.dumps(e) + "\n" for e in evs), encoding="utf-8")

    def read_log(self):
        text = Path(self.d, ".work/s/orch.jsonl").read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines() if line.strip()]

    def dispatch_of(self, sid):
        return next(e for e in self.read_log() if e["ev"] == "dispatch" and e["id"] == sid)

    def drive(self, finished):
        """`next` until `done`: the open dispatch of a step not in FINISHED is answered as a late report; every dispatched batch gets its verdicts."""
        for _ in range(MAX_CALLS):
            r = self.go("next")
            if r["action"] == "done":
                return r
            if r["action"] == "ask_main" and "master-merged" in r["message"]:  # the lead merged dev into master (tailpost)
                self.go("skip", "--step", "master-merged")
                continue
            m = UNREPORTED_RE.search(r.get("message", "")) if r["action"] == "ask_main" else None
            if m:
                d = self.dispatch_of(m[1])
                self.assertNotIn((d["task"], d["role"]), finished, f"finished step {d['task']} {d['role']} has no DONE report")
                self.answer({"id": m[1], "agent": d["agent"]}, VERDICT_LINE.format(VERDICTS.get(d["agent"], "DONE")))
                continue
            self.assertEqual(r["action"], "dispatch", r)
            for d in r["dispatches"]:
                self.answer(d, VERDICT_LINE.format(VERDICTS.get(d["agent"], "DONE")))
        raise AssertionError(f"no done after {MAX_CALLS} next calls")

    def resume(self, log, finished):
        """Write the old log, drive it to done, and assert no step in FINISHED was dispatched again."""
        for task, role in finished:  # the fixture itself: each finished step carries its passing report
            reps = [e for e in log.evs if e["ev"] == "report" and e["task"] == task and e["role"] == role]
            skipped = any(e["ev"] == "skip" and e["task"] == task for e in log.evs)  # a lead skip finishes a step too
            self.assertTrue(skipped or (reps and reps[-1]["verdict"] in PASSING), f"fixture: {task} {role} has no passing report")
        self.write_stage(log.evs)
        base = len(log.evs)
        r = self.drive(finished)
        self.assertEqual(r["action"], "done", r)
        new = [e for e in self.read_log()[base:] if e["ev"] == "dispatch"]
        again = sorted({(e["task"], e["role"]) for e in new} & finished)
        self.assertEqual(again, [], "finished steps dispatched again")

    def test_c1_stopped_in_a_dev_step(self):
        log = Log()
        log.passed("task-1")
        log.step("task-2", "dev")  # open: the session stopped in the dev step
        self.resume(log, {("task-1", "dev"), ("task-1", "reviewer")})

    def test_c2_merge_w2_dispatched_and_not_reported(self):
        log = Log()
        log.passed("task-1")
        log.passed("task-2")
        log.merged(1)
        log.passed("task-3")
        log.passed("task-4")
        log.step("merge-w2", "merger")  # open: dispatched, never reported
        self.resume(log, FINISHED_WAVE_ONE | FINISHED_WAVE_TWO | {("merge-w1", "merger")})

    def test_c3_merge_w2_failed_with_its_fix_step_open(self):
        log = Log()
        log.passed("task-1")
        log.passed("task-2")
        log.merged(1)
        log.passed("task-3")
        log.passed("task-4")
        log.step("merge-w2", "merger", "FAIL")
        log.step("merge-fix-w2", "merger", model="sonnet")  # open: the one Sonnet fix
        self.resume(log, FINISHED_WAVE_ONE | FINISHED_WAVE_TWO | {("merge-w1", "merger")})

    def test_c4_wave_one_merged_wave_two_half_passed(self):
        log = Log()
        log.passed("task-1")
        log.passed("task-2")
        log.merged(1)
        log.passed("task-3")  # task-4 never started
        self.resume(log, FINISHED_WAVE_ONE | {("merge-w1", "merger"), ("task-3", "dev"), ("task-3", "reviewer")})

    def test_c5_late_merge_open(self):
        log = Log()
        log.passed("task-1")
        log.passed("task-2")
        log.merged(1)
        log.passed("task-3")
        log.passed("task-4")
        log.step("merge-w1-late", "merger", tasks=["task-2"])  # open: late batch of wave 1
        self.resume(log, FINISHED_WAVE_ONE | FINISHED_WAVE_TWO | {("merge-w1", "merger")})

    def test_c6_partial_merge_open(self):
        log = Log()
        log.passed("task-1")
        log.passed("task-2")
        log.step("merge-w1-p2", "script", model=None)  # open: partial merge of the finished tasks of wave 1
        self.resume(log, FINISHED_WAVE_ONE)

    def test_c7_wave_merge_skipped_by_the_lead(self):
        log = Log()
        log.passed("task-1")
        log.passed("task-2")
        log.evs.append({"ev": "skip", "task": "merge-w1", "note": "lead skipped the wave merge"})
        log.passed("task-3")
        log.passed("task-4")
        self.resume(log, FINISHED_WAVE_ONE | FINISHED_WAVE_TWO | {("merge-w1", "merger")})

    def test_c8_all_tasks_merged_only_final_steps_left(self):
        log = Log()
        log.passed("task-1")
        log.passed("task-2")
        log.merged(1)
        log.passed("task-3")
        log.passed("task-4")
        log.merged(2)
        self.resume(log, FINISHED_WAVE_ONE | FINISHED_WAVE_TWO | {("merge-w1", "merger"), ("merge-w2", "merger")})
