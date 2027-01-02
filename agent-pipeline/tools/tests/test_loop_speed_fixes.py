"""Guards against repeating script steps, note lines read as tasks, and reruns of checks already green on the same tree."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline import event_links, gate_record, script_repeat
from pipeline.configuration import EV_DISPATCH, EV_REPORT, SCRIPT_REPEAT_MAX
from pipeline.tasks import duplicate_problem, parse_tasks

WHY = "job check"


def disp(rid, answers, role="script"):
    return {"ev": EV_DISPATCH, "id": rid, "task": "task-1", "role": role, "why": WHY, "answers": answers}


def report(rid, role="script"):
    return {"ev": EV_REPORT, "id": rid, "task": "task-1", "role": role}


class ChainPastRetryRecordTest(unittest.TestCase):
    def test_dispatch_after_a_report_recorded_without_dispatch_counts(self):
        full = [report("retry-1", "dev"), report("retry-2", "dev"), disp("a1", "retry-2")]
        self.assertIsNone(event_links.reacts_to(full, full[2], "retry-1"))


class RepeatingScriptTest(unittest.TestCase):
    def evs(self, runs):
        return [report("r0", "dev")] + [e for i in range(runs) for e in (disp(f"a{i}", ""), report(f"a{i}"))]

    def test_stops_at_the_limit(self):
        step = {"agent": "script", "task": "task-1", "why": WHY}
        self.assertFalse(script_repeat.repeating(self.evs(SCRIPT_REPEAT_MAX - 1), step, None))
        self.assertTrue(script_repeat.repeating(self.evs(SCRIPT_REPEAT_MAX), step, None))

    def test_a_new_agent_report_resets_the_count(self):
        step = {"agent": "script", "task": "task-1", "why": WHY}
        self.assertFalse(script_repeat.repeating([*self.evs(SCRIPT_REPEAT_MAX), report("r1", "dev")], step, None))


class TasksSectionTest(unittest.TestCase):
    def md(self, text):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = Path(d.name) / "TASKS.md"
        p.write_text(text, encoding="utf-8")
        return str(p)

    def test_note_outside_the_tasks_section_is_not_a_task(self):
        p = self.md("## Tasks\n- task-1 real\n## Carried\n- task-1 phase 01 changed a count\n- task-9 note\n")
        self.assertEqual([t["id"] for t in parse_tasks(p)], ["task-1"])
        self.assertIsNone(duplicate_problem(p))

    def test_two_lines_for_one_id_are_a_problem(self):
        p = self.md("## Tasks\n- task-1 a\n- task-1 b\n")
        self.assertIn("task-1", duplicate_problem(p) or "")


class PassedGatesTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.repo = Path(d.name)
        subprocess.run(["git", "init", "-q", d.name], check=True)
        (self.repo / "a.txt").write_text("1", encoding="utf-8")
        subprocess.run(["git", "-C", d.name, "add", "a.txt"], check=True)
        subprocess.run(["git", "-C", d.name, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "a"], check=True)

    def test_hit_on_the_same_tree_and_miss_after_a_change(self):
        gate_record.record(str(self.repo), gate_record.shell_argv("make check"), 0)
        self.assertIn("make check", gate_record.passed_gates(str(self.repo), ["make check"]))
        self.assertEqual(gate_record.passed_gates(str(self.repo), ["make check"], {"X": "1"}), {})
        (self.repo / "a.txt").write_text("2", encoding="utf-8")
        self.assertEqual(gate_record.passed_gates(str(self.repo), ["make check"]), {})

    def test_red_run_is_not_reused(self):
        gate_record.record(str(self.repo), gate_record.shell_argv("make check"), 1)
        self.assertEqual(gate_record.passed_gates(str(self.repo), ["make check"]), {})
