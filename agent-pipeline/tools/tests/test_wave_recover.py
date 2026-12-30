import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from orch_harness import PhaseHarness, start_index_patch, stop_index_patch
from pipeline import cli_wave
from pipeline.configuration import EV_DISPATCH, EV_RETRY, MERGE_BATCH_STEP_PREFIX, PGID_FILE_NAME, STALE_RERUN_MAX
from pipeline.ctx import Ctx
from pipeline.steps_history import history
from pipeline.util import append_event, read_jsonl

MAX_CALLS = 200  # bound on `next` calls for the drive: a run that never reaches `done` fails instead of looping
TASKS_MD = (
    "| task | what | owner | price | review |\n"
    "|---|---|---|---|---|\n"
    "| task-1 | a | dev | 1 | wave 1, haiku |\n"
    "| task-2 | b | dev | 1 | wave 1, haiku |\n"
    "\n## Graph\nwave 1: task-1, task-2\nflags: no-retro\n"
)
UNREPORTED_RE = re.compile(r"^(\S+) \(.*\) was dispatched but never reported")  # the message `next` gives for an open dispatch
VERDICTS = {  # the verdict each agent's fake session reports; agents not listed answer DONE
    "reviewer": "PASS",
    "tester": "PASS",
    "web-tester": "PASS",
    "arch-auditor": "CLEAN",
    "sec-auditor": "CLEAN",
    "ux-reviewer": "CLEAN",
    "script": "DONE",
}


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


def _reap(child):
    """Kill a still-running child and wait for it, so a failing test leaves no process or zombie."""
    if child.poll() is None:
        child.kill()
    child.wait()


class RecoverUnreportedTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="wave-recover-")
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name
        self.c = Ctx(SimpleNamespace(stage="s", dir=self.d))
        os.makedirs(self.c.w, exist_ok=True)

    def dispatch(self, i, task="task-1", role="dev", **extra):
        append_event(self.c.log, {"ev": EV_DISPATCH, "id": f"d{i}", "task": task, "role": role, **extra})

    def retries(self):
        return [e for e in read_jsonl(self.c.log) if e["ev"] == EV_RETRY]

    def test_several_cut_steps_get_one_rerun_each(self):
        # two dev steps and a merge batch, all cut at once: each step gets its own stale re-run
        self.dispatch(1, task="task-1")
        self.dispatch(2, task="task-2")
        self.dispatch(3, task="merge-b1", role="merge", tasks=["task-1", "task-2"])
        self.assertEqual(cli_wave.recover_unreported(self.c), 3)
        self.assertEqual(sorted(e["task"] for e in self.retries()), ["merge-b1", "task-1", "task-2"])

    def test_rerun_of_a_batch_keeps_its_key_and_members(self):
        # the re-run of merge-b1 names the same members, so no new batch with them forms beside it
        self.dispatch(1, task="merge-b1", role="merge", tasks=["task-1", "task-2"])
        self.assertEqual(cli_wave.recover_unreported(self.c), 1)
        (rerun,) = self.retries()
        self.assertEqual(rerun["task"], "merge-b1")
        self.assertEqual(rerun["tasks"], ["task-1", "task-2"])

    def test_rerun_limit_applies_to_each_step_on_its_own(self):
        # the batch is re-run up to STALE_RERUN_MAX times while the dev steps keep their own budget
        self.dispatch(1, task="task-1")
        self.dispatch(2, task="merge-b1", role="merge", tasks=["task-1"])
        for i in range(1, STALE_RERUN_MAX + 1):
            self.assertEqual(cli_wave.recover_unreported(self.c), 2, f"re-run {i} of {STALE_RERUN_MAX}")
            self.dispatch(i + 2, task="task-1")
            self.dispatch(i + 100, task="merge-b1", role="merge", tasks=["task-1"])
        self.assertEqual(cli_wave.recover_unreported(self.c), 0)

    def test_rerun_limit_comes_from_the_setting(self):
        # the setting allows STALE_RERUN_MAX re-runs of one task and role; the next dispatch that dies is the lead's call
        self.dispatch(1)
        for i in range(1, STALE_RERUN_MAX + 1):
            self.assertEqual(cli_wave.recover_unreported(self.c), 1, f"re-run {i} of {STALE_RERUN_MAX}")
            self.dispatch(i + 1)
        self.assertEqual(cli_wave.recover_unreported(self.c), 0)

    def test_script_step_is_re_run_after_every_reboot(self):
        # a script step cut by more driver deaths than STALE_RERUN_MAX allows a session: each one re-runs it, none blocks the driver
        for role in ("script", "merge"):
            with self.subTest(role=role):
                for i in range(1, STALE_RERUN_MAX + 4):
                    self.dispatch(f"{role}{i}", task=f"task-{role}", role=role, agent="script")
                    self.assertEqual(cli_wave.recover_unreported(self.c), 1, f"death {i}")

    def test_history_after_two_lost_runs_of_a_script_step_ends_at_the_dev_report(self):
        # both lost runs leave the history: the next step is computed from the dev's result, not from a retry marker
        self.dispatch("a", role="dev")
        append_event(self.c.log, {"ev": "report", "id": "da", "task": "task-1", "role": "dev", "verdict": "DONE", "file": "r.md"})
        for i in ("b", "c"):
            self.dispatch(i, role="script", agent="script")
            self.assertEqual(cli_wave.recover_unreported(self.c), 1)
        self.assertEqual([(e["ev"], e["id"]) for e in history(read_jsonl(self.c.log), "task-1")], [("dispatch", "da"), ("report", "da")])

    def test_other_role_has_its_own_rerun(self):
        self.dispatch(1, role="dev")
        self.assertEqual(cli_wave.recover_unreported(self.c), 1)
        self.dispatch(2, role="reviewer")
        self.assertEqual(cli_wave.recover_unreported(self.c), 1)


class KillStaleSessionsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="wave-pgid-")
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name
        self.c = Ctx(SimpleNamespace(stage="s", dir=self.d))
        os.makedirs(self.c.w, exist_ok=True)

    def spawn_session(self):
        """A real sleeping child in its own process group, as a session of the dead driver."""
        # killed by the cleanup; the sleep never ends
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
        self.addCleanup(_reap, p)
        return p

    def test_recover_kills_the_live_group_listed_in_the_pgid_file(self):
        p = self.spawn_session()
        with open(os.path.join(self.c.w, PGID_FILE_NAME), "w", encoding="utf-8") as f:
            f.write(f"{p.pid}\n")
        append_event(self.c.log, {"ev": EV_DISPATCH, "id": "d1", "task": "task-1", "role": "dev"})
        self.assertEqual(cli_wave.recover_unreported(self.c), 1)
        self.assertEqual(p.wait(timeout=30), -9)  # SIGKILL: the session is gone before the re-run starts
        self.assertFalse(os.path.exists(os.path.join(self.c.w, PGID_FILE_NAME)))

    def test_no_unreported_dispatch_leaves_the_group_alone(self):
        p = self.spawn_session()
        with open(os.path.join(self.c.w, PGID_FILE_NAME), "w", encoding="utf-8") as f:
            f.write(f"{p.pid}\n")
        self.assertEqual(cli_wave.recover_unreported(self.c), 0)
        self.assertIsNone(p.poll())


class CutBatchDrivesToDoneTest(PhaseHarness, unittest.TestCase):
    """Two passed tasks and their merge batch cut at once: after the stale re-run the log drives to done, no finished step runs again."""

    def setUp(self):
        super().setUp()
        Path(self.d, ".work/s/TASKS.md").write_text(TASKS_MD, encoding="utf-8")
        for tid in ("task-1", "task-2"):
            self.write_task_md(tid)
        self.evs: list[dict] = []
        self.n = 0
        self.step("task-1", "dev", "DONE")
        self.step("task-1", "reviewer", "PASS")
        self.step("task-2", "dev", "DONE")
        self.step("task-2", "reviewer", "PASS")
        self.step("merge-b1", "merger", None, tasks=["task-1", "task-2"])  # cut: dispatched, never reported
        Path(self.d, ".work/s/orch.jsonl").write_text("".join(json.dumps(e) + "\n" for e in self.evs), encoding="utf-8")

    def log_events(self):
        return [json.loads(x) for x in Path(self.d, ".work/s/orch.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]

    def step(self, task, role, verdict, **extra):
        self.n += 1
        sid = f"a{self.n}"
        self.evs.append({"ev": "dispatch", "id": sid, "task": task, "role": role, "agent": role, "model": "haiku", **extra})
        if verdict is not None:
            self.evs.append({"ev": "report", "id": sid, "task": task, "role": role, "verdict": verdict, "file": f"/r/{sid}.md", "t": 1})

    def test_cut_batch_reruns_once_and_drives_to_done(self):
        finished = {("task-1", "dev"), ("task-1", "reviewer"), ("task-2", "dev"), ("task-2", "reviewer")}
        base = len(self.evs)  # the log lines before the recovery and the drive
        self.assertEqual(cli_wave.recover_unreported(Ctx(SimpleNamespace(stage="s", dir=self.d))), 1)
        for _ in range(MAX_CALLS):
            r = self.go("next")
            if r["action"] == "done":
                break
            if r["action"] == "ask_main" and "master-merged" in r["message"]:  # the lead merged dev into master (tailpost)
                self.go("skip", "--step", "master-merged")
                continue
            m = UNREPORTED_RE.search(r.get("message", "")) if r["action"] == "ask_main" else None
            if m:  # the fake session of an open step answers now
                d = next((e for e in self.log_events() if e["ev"] == EV_DISPATCH and e["id"] == m[1]), None)
                if d is None:
                    self.fail(f"open step {m[1]} has no dispatch event: {r['message']}")
                self.answer({"id": m[1], "agent": d["agent"]}, "VERDICT: " + VERDICTS.get(d["agent"], "DONE"))
                continue
            self.assertEqual(r["action"], "dispatch", r)
            for d in r["dispatches"]:
                self.answer(d, "VERDICT: " + VERDICTS.get(d["agent"], "DONE"))
        else:
            self.fail(f"no done after {MAX_CALLS} next calls")
        again = {(e["task"], e["role"]) for e in self.log_events()[base:] if e["ev"] == EV_DISPATCH} & finished
        self.assertEqual(again, set(), "finished steps dispatched again")
        # no second merge batch with the same members forms beside the re-run: the only batch key dispatched is merge-b1 (the wave merge is not a batch)
        batches = {e["task"] for e in self.log_events()[base:] if e["ev"] == EV_DISPATCH and e["task"].startswith(MERGE_BATCH_STEP_PREFIX)}
        self.assertLessEqual(batches, {"merge-b1"}, "a merge batch other than the re-run was dispatched")


if __name__ == "__main__":
    unittest.main()
