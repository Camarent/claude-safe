"""`plan.py task --before N`: renumbering, started tasks, cycles, overlap, and what wave.py (graph.decide) and the counters see afterwards."""

import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan, graph, graph_merge_steps, progress
from pipeline.plan_insert import _rename_files, shift_waves
from pipeline.tasks import parse_tasks
from tests.isolated import isolate_cwd
from tests.support.tmpdirs import tracked_mkdtemp

T1, T2, T3, T4, T5 = "task-1", "task-2", "task-3", "task-4", "task-5"  # task ids; asserts use these names, not literals (path-dependent check)

FLAGS = "no-merge no-test no-audit no-retro no-index no-push no-clean"


class InsertBefore(unittest.TestCase):
    def setUp(self):
        isolate_cwd(self)
        self.d = tracked_mkdtemp()
        subprocess.run(["git", "-C", self.d, "init", "-q"], check=True)  # plan check wants Predicted paths inside a git repo
        self.w = Path(self.d, ".work", "s")
        Path(self.d, "pipeline.json").write_text(json.dumps({"gate": False, "testrun": False, "qualityrun": False}), encoding="utf-8")
        self.p("stage-init", "--stage", "s", "--goal", "g", "--flags", FLAGS)

    def p(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli_plan.main([*argv, "--dir", self.d])
        return rc, out.getvalue(), err.getvalue()

    def task(self, n, paths, **kw):
        extra = [x for k, v in kw.items() for x in (f"--{k.replace('_', '-')}", str(v))]
        return self.p("task", "--stage", "s", "--id", str(n), "--title", f"Do {n}", "--paths", paths, "--test", "echo ok", "--done", "ok", *extra)

    def before(self, n, paths, **kw):
        extra = [x for k, v in kw.items() for x in (f"--{k.replace('_', '-')}", str(v))]
        return self.p("task", "--stage", "s", "--before", str(n), "--title", "New", "--paths", paths, "--test", "echo ok", "--done", "ok", *extra)

    def chain(self):
        self.task(1, "a/x.py")
        self.task(2, "b/y.py", depends="1")
        self.task(3, "c/z.py", depends="2")

    def parsed(self):
        return {t["id"]: (t["wave"], t.get("depends", [])) for t in parse_tasks(str(self.w / "TASKS.md"))}

    def log(self, *events):
        (self.w / "orch.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")

    def test_renumbers_later_tasks_files_depends_and_graph(self):
        self.chain()
        rc, out, _ = self.before(2, "a/x.py")  # overlaps task-1: holds the new task in wave 2
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.parsed(), {T1: (1, []), T2: (2, [T1]), T3: (3, [T1, T2]), T4: (4, [T3])})  # T2 gains the wave-chain edge on T1
        self.assertIn(f"# {T3}: Do 2", (self.w / f"{T3}.md").read_text(encoding="utf-8"))
        self.assertIn("Wave: W3", (self.w / f"{T3}.md").read_text(encoding="utf-8"))
        self.assertIn(f"# {T2}: New", (self.w / f"{T2}.md").read_text(encoding="utf-8"))
        self.assertIn(f"wave 2: {T2} | wave 3: {T3} | wave 4: {T4}", (self.w / "TASKS.md").read_text(encoding="utf-8"))

    def test_id_of_a_started_task_is_refused(self):
        self.task(1, "a/x.py")
        self.log({"ev": "dispatch", "task": "task-1", "id": "a1"})
        before = (self.w / "task-1.md").read_text(encoding="utf-8")
        rc, _, err = self.task(1, "b/y.py")
        self.assertNotEqual(rc, 0)
        self.assertIn("already started", err)
        self.assertEqual((self.w / f"{T1}.md").read_text(encoding="utf-8"), before)
        self.assertEqual(self.task(2, "b/y.py")[0], 0)

    def test_started_task_keeps_its_id_and_new_gets_the_next_free_one(self):
        self.task(1, "a/x.py")
        self.task(2, "b/y.py")
        self.task(3, "c/z.py")
        self.log({"ev": "dispatch", "task": "task-3", "id": "a1"})
        rc, out, _ = self.before(2, "n/new.py")
        self.assertEqual(rc, 0, out)
        self.assertIn("nothing is renumbered", out)
        self.assertEqual(self.parsed(), {T1: (1, []), T2: (2, [T4]), T3: (1, []), T4: (1, [])})

    def test_started_target_gets_the_first_idle_wave_and_lists_started_tasks(self):
        self.chain()
        self.log({"ev": "dispatch", "task": "task-1", "id": "a1"}, {"ev": "dispatch", "task": "task-2", "id": "a2"})
        rc, out, _ = self.before(2, "b/y.py")  # overlaps task-2: holds the new task in wave 3
        self.assertEqual(rc, 0, out)
        self.assertIn(f"first wave with no started task; started before it: {T1}, {T2}", out)
        self.assertEqual(self.parsed(), {T1: (1, []), T2: (2, [T1]), T3: (3, [T2]), T4: (3, [T2])})  # T4 gains the wave-chain edge on T2

    def test_insert_onto_started_target_never_lands_in_a_started_wave(self):
        self.chain()
        self.log(
            {"ev": "dispatch", "task": "task-1", "id": "a1"}, {"ev": "dispatch", "task": "task-2", "id": "a2"}, {"ev": "dispatch", "task": "task-3", "id": "a3"}
        )
        rc, out, err = self.before(3, "a/x.py")  # overlaps task-1 (wave 1): the dependency wave is 2, a started wave
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.parsed()[T4][0], 4)  # the first idle wave after task-3 (wave 3), not wave 2
        self.assertIn(
            f"runs in wave 4, the first wave with no started task; started before it: {T1}, {T2}, {T3}", out
        )  # the note names only the idle wave and the started tasks

    def test_shift_waves_never_pulls_a_task_back_down_to_a_lower_dep_wave(self):
        ents = [
            {"id": T1, "wave": 1, "depends": []},
            {"id": T2, "wave": 2, "depends": [T1]},
            {"id": T3, "wave": 3, "depends": [T2]},
            {"id": T4, "wave": 4, "depends": [T1]},  # dep wave + 1 = 2, a started wave
        ]
        shift_waves(ents, {T1, T2, T3})
        self.assertEqual(ents[3]["wave"], 4)  # shift_waves only raises, it never pulls the chosen wave back down

    def test_adding_a_task_with_depends_on_sharing_tasks_is_accepted(self):
        self.assertEqual(self.task(1, "data/k.jsonl (rows)")[0], 0)
        self.assertEqual(self.task(2, "data/k.jsonl (rows)")[0], 0)  # a shared (rows) file is fine in one wave
        rc, _, err = self.task(3, "data/k.jsonl", depends="1")  # the whole file shares with task-1: depends orders it
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.parsed()[T3], (2, [T1, T2]))  # the sharing task-2 is also a dependency: derived from the shared path

    def test_a_started_step_that_is_not_a_task_does_not_break_the_note(self):
        self.chain()
        self.log({"ev": "skip", "task": "final-test"}, {"ev": "dispatch", "task": "task-1", "id": "a1"}, {"ev": "dispatch", "task": "task-2", "id": "a2"})
        rc, out, err = self.before(2, "b/y.py")  # overlaps task-2: holds the new task in wave 3
        self.assertEqual(rc, 0, err)
        self.assertIn(f"started before it: {T1}, {T2}", out)
        self.assertNotIn("final-test", out)

    def test_refuses_started_dependent_that_must_wait(self):
        self.chain()
        self.log({"ev": "dispatch", "task": "task-3", "id": "a1"})
        before = (self.w / "TASKS.md").read_text(encoding="utf-8")
        rc, _, err = self.before(2, "n/new.py")
        self.assertEqual(rc, 2)
        self.assertIn(f"{T3} has started", err)
        self.assertEqual(before, (self.w / "TASKS.md").read_text(encoding="utf-8"))

    def test_started_dependent_is_refused(self):
        self.task(1, "a/x.py")
        self.task(2, "b/y.py")
        self.task(3, "c/z.py", depends="2")
        self.log({"ev": "skip", "task": "task-3"})
        rc, _, err = self.before(2, "n/new.py")
        self.assertEqual(rc, 2)
        self.assertIn(f"{T3} has started", err)

    def test_cycle_unknown_and_overlap_rejected(self):
        self.chain()
        rc, _, err = self.before(1, "n/new.py", depends="3")
        self.assertEqual((rc, "cycle" in err), (2, True))
        self.assertEqual(self.before(2, "n/new.py", depends="9")[0], 2)
        self.assertEqual(self.before(9, "n/new.py")[0], 2)
        self.task(4, "d/q.py")
        rc, _, err = self.before(4, "a/x.py", depends="1")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.parsed()[T4][1], [T1])  # task-4 is the new task; the old task-4 moved to task-5
        self.assertEqual(sorted(self.parsed()), [T1, T2, T3, T4, T5])

    def test_check_runs_on_the_result(self):
        self.chain()
        rc, out, _ = self.before(3, ", ".join(f"p/f{i}.py" for i in range(30)))
        self.assertEqual(rc, 2)
        self.assertIn(T3, out)

    def test_wave_reloads_the_list_and_dispatches_the_new_task_first(self):
        self.task(1, "a/x.py")
        self.task(2, "b/y.py", depends="1")
        a = SimpleNamespace(dir=self.d, stage="s")
        done = [
            {"ev": "dispatch", "task": "task-1", "id": "a1", "agent": "dev", "role": "dev", "model": "haiku", "why": None},
            {"ev": "report", "task": "task-1", "id": "a1", "role": "dev", "verdict": "DONE", "file": "d.md"},
            {"ev": "dispatch", "task": "task-1", "id": "b1", "agent": "reviewer", "role": "reviewer", "model": "haiku", "why": None},
            {"ev": "report", "task": "task-1", "id": "b1", "role": "reviewer", "verdict": "PASS", "file": "r.md"},
        ]
        self.log(*done)
        self.assertEqual([x["task"] for x in graph.decide(a)["dispatches"]], [T2])
        self.assertEqual(self.before(2, "a/x.py")[0], 0)  # overlaps task-1: holds the new task in wave 2; waves are running, task-2 has not started
        with mock.patch.object(graph_merge_steps, "run_index", return_value=0):
            self.assertEqual([x["task"] for x in graph.decide(a)["dispatches"]], [T2])
            self.assertIn("New", (self.w / f"{T2}.md").read_text(encoding="utf-8"))
            blocked = [
                {"ev": "dispatch", "task": "task-2", "id": "a2", "agent": "dev", "role": "dev", "model": "haiku", "why": None},
                {"ev": "report", "task": "task-2", "id": "a2", "role": "dev", "verdict": "BLOCKED", "file": "d.md"},
            ]
            self.log(*done, *blocked)
            r = graph.decide(a)
        self.assertEqual(r["action"], "ask_main")
        self.assertIn(f"held back by them, not started: {T3}", r["message"])

    def test_counters_count_the_new_step(self):
        self.task(1, "a/x.py")
        self.task(2, "b/y.py", depends="1")
        self.before(2, "n/new.py")
        self.log({"ev": "skip", "task": "task-1"})
        c = SimpleNamespace(w=str(self.w), log=str(self.w / "orch.jsonl"), metrics=str(self.w / "metrics.jsonl"), tasks=dict, disp=0, limit=0, cost=0.0)
        line = progress.status_line(c, [])
        self.assertIn("tasks 1/3 done", line)


class RenameTaskRefs(unittest.TestCase):
    def test_path_segment_keeps_name_and_other_references_renumber(self):
        d = tracked_mkdtemp()
        text = f"Predicted: /w/{T3}/claude-safe/x.py\nafter {T3}/{T4} land, {T3} done\n"
        Path(d, "task-9.md").write_text(text, encoding="utf-8")
        _rename_files(d, {T3: T4, T4: T5})
        self.assertEqual(Path(d, "task-9.md").read_text(encoding="utf-8"), f"Predicted: /w/{T3}/claude-safe/x.py\nafter {T4}/{T5} land, {T4} done\n")

    def test_every_id_of_a_slash_list_renumbers(self):
        d = tracked_mkdtemp()
        Path(d, "task-9.md").write_text(f"after {T3}/{T4}/{T5} land\n", encoding="utf-8")
        T6 = "task-6"  # the id the last list entry becomes; named so the assert holds no literal id
        _rename_files(d, {T3: T4, T4: T5, T5: T6})
        self.assertEqual(Path(d, "task-9.md").read_text(encoding="utf-8"), f"after {T4}/{T5}/{T6} land\n")


if __name__ == "__main__":
    unittest.main()
