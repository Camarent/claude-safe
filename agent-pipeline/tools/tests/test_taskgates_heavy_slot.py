"""Heavy task gates and the skipped-tier base run share the machine-wide heavy slot: a heavy task gate holds the heavy and normal slots around its gate run, a non-heavy one takes none; the skipped tiers run once per stage under a stage lock, inside a heavy slot, released before the task gate's own slots are needed again."""

import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from audit import taskgates
from pipeline import gate_slots
from pipeline.configuration import ENV_GATE_KIND, GATE_KIND_FULL, GATE_KIND_TASK
from pipeline.configuration.layout import BASE_TIERS_LOCK_DIR, WORK_DIR


class HeavySlotTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.slots = tempfile.mkdtemp()  # the machine-wide slot folder, here a temp one
        self.addCleanup(shutil.rmtree, self.slots, True)
        patches = [
            mock.patch.object(gate_slots, "slot_dir", return_value=self.slots),
            mock.patch.object(taskgates.testrun, "workdir", return_value="/job"),
            mock.patch.object(taskgates, "content_sha", return_value="aaaa"),
            mock.patch.object(taskgates, "no_change", return_value=False),
            mock.patch.object(taskgates, "_base_problem", return_value=""),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.ran: list = []  # (cwd, command) of every gate command the fake runner ran
        self.heavy_seen: list = []  # slot files present when a task gate command ran
        self.brief = ""

    def write_config(self, **extra):
        cfg = {
            "worktrees": True,
            "gate_flake_rerun": False,
            "gates": [{"name": "lint", "cmd": "mylint"}],
            "gates_merge": [{"name": "browser", "cmd": "mybrowser"}],
            **extra,
        }
        with open(os.path.join(self.d, "pipeline.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f)

    def write_brief(self, text):
        os.makedirs(os.path.join(self.d, WORK_DIR, "s"))
        with open(os.path.join(self.d, WORK_DIR, "s", "task-1.md"), "w", encoding="utf-8") as f:
            f.write(text)

    def runner(self, cmd, **kw):
        self.ran.append((kw["cwd"], cmd))
        if kw["cwd"] == "/job":
            self.heavy_seen.append(sorted(os.listdir(self.slots)))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def run_task(self):
        return taskgates.run("s", "task-1", self.d, runner=self.runner)

    def tier_commands(self):
        return [cmd for cwd, cmd in self.ran if cwd == self.d]


class TaskGateSlotTest(HeavySlotTest):
    def test_non_heavy_task_gate_takes_no_slot(self):
        self.write_config()
        self.write_brief("no heavy line\n")
        v, _ = self.run_task()
        self.assertEqual(v, "DONE")
        self.assertEqual(self.heavy_seen, [[]])  # no slot file at all while the gate ran

    def test_heavy_task_gate_takes_heavy_and_normal_slot(self):
        self.write_config()
        self.write_brief("Heavy: yes\n")
        v, _ = self.run_task()
        self.assertEqual(v, "DONE")
        self.assertIn("heavy-0", self.heavy_seen[0])  # the heavy slot was taken for the gate run
        self.assertIn("slot-0", self.heavy_seen[0])

    def test_gate_heavy_key_makes_the_task_gate_heavy(self):
        self.write_config(gate_heavy=True)
        v, _ = self.run_task()
        self.assertEqual(v, "DONE")
        self.assertIn("heavy-0", self.heavy_seen[0])

    def test_heavy_task_gate_without_heavy_cap_takes_only_a_normal_slot(self):
        # gate_heavy_slots=0 means no heavy cap: a heavy task gate still holds a normal slot and takes no heavy slot
        self.write_config(gate_heavy=True, gate_heavy_slots=0)
        v, _ = self.run_task()
        self.assertEqual(v, "DONE")
        self.assertIn("slot-0", self.heavy_seen[0])
        self.assertNotIn("heavy-0", self.heavy_seen[0])

    def test_gate_heavy_with_skipped_tiers_runs_on_one_heavy_slot(self):
        # C3: the task gate's heavy slot is released before the skipped tiers take theirs: one heavy slot is enough
        self.write_config(gate_heavy=True, gate_heavy_slots=1)
        v, text = self.run_task()
        self.assertEqual(v, "DONE", text)
        self.assertEqual(len(self.tier_commands()), 1)  # the skipped tier ran once, in the base
        self.assertIn("mybrowser", str(self.tier_commands()[0]))


class BaseTierSlotTest(HeavySlotTest):
    def base_call(self, cfg):
        return taskgates.base_tier_lines(cfg, self.d, "s", self.d, ["mylint"], {}, self.runner)

    def test_skipped_tiers_run_inside_a_heavy_slot(self):
        self.write_config()
        cfg = taskgates.project(self.d)
        seen: list = []

        def runner(_cmd, **_kw):
            seen.append(sorted(os.listdir(self.slots)))
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        taskgates.base_tier_lines(cfg, self.d, "s", self.d, ["mylint"], {}, runner)
        self.assertIn("heavy-0", seen[0])  # the browser tier ran while the heavy slot was held

    def test_skipped_tiers_run_with_the_full_gate_time_limit(self):
        # a task-kind run is killed at the agent-tool cap, mid test, so a full tier leaves its scratch files in the main checkout
        self.write_config()
        cfg = taskgates.project(self.d)
        kinds: list = []

        def runner(_cmd, **kw):
            kinds.append(kw["env"].get(ENV_GATE_KIND))
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        taskgates.base_tier_lines(cfg, self.d, "s", self.d, ["mylint"], {ENV_GATE_KIND: GATE_KIND_TASK}, runner)
        self.assertEqual(kinds, [GATE_KIND_FULL])

    def test_a_comparison_another_call_still_runs_is_waited_for_no_longer_than_the_budget(self):
        self.write_config()
        cfg = taskgates.project(self.d)
        with gate_slots.held(1, base=os.path.join(self.d, ".work", "s", taskgates.BASE_TIERS_LOCK_DIR)):
            lines = taskgates.base_tier_lines(cfg, self.d, "s", self.d, ["mylint"], {}, self.runner, gate_slots.WaitBudget(0.0))
        self.assertEqual(lines, [taskgates.BASE_TIERS_BUSY_LINE])
        self.assertIn("not green", lines[0])
        self.assertEqual(self.tier_commands(), [])

    def test_two_concurrent_base_tier_calls_run_the_skipped_tiers_once(self):
        self.write_config()
        cfg = taskgates.project(self.d)
        entered, release = threading.Event(), threading.Event()
        calls: list = []

        def runner(cmd, **_kw):
            calls.append(cmd)
            entered.set()
            release.wait(10)  # the first call sits in the tiers until the second call is queued
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        def call():
            taskgates.base_tier_lines(cfg, self.d, "s", self.d, ["mylint"], {}, runner)

        first = threading.Thread(target=call)
        first.start()
        self.addCleanup(first.join, 10)
        self.assertTrue(entered.wait(10))
        second = threading.Thread(target=call)
        second.start()
        self.addCleanup(second.join, 10)
        second.join(0.5)  # the second call waits on the stage lock; it cannot run the tiers yet
        release.set()
        first.join(10)
        second.join(10)
        self.assertEqual(len(calls), 1)  # the second call re-read the stamp and ran nothing

    def test_stage_lock_folder_is_under_the_stage_work_folder(self):
        self.write_config()
        self.base_call(taskgates.project(self.d))
        self.assertTrue(os.path.isdir(os.path.join(self.d, WORK_DIR, "s", BASE_TIERS_LOCK_DIR)))


if __name__ == "__main__":
    unittest.main()
