"""`plan.py task --before N`: renumbering, started tasks, cycles, overlap, and what graph.decide and the counters see afterwards. Asserts name depends and ids, never a wave value."""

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
from pipeline import cli_plan, graph, graph_legacy, graph_merge_steps, progress
from pipeline.configuration import EV_DISPATCH, MERGE_STEP_PREFIX
from pipeline.plan_insert import _rename_files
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

    def test_a_row_the_writer_cannot_read_refuses_every_write_and_changes_nothing(self):
        """The driver runs a hand-written ` - review` row, but a rewrite of TASKS.md would drop it: each writing command refuses first."""
        self.chain()
        tasks = self.w / "TASKS.md"
        tasks.write_text(tasks.read_text(encoding="utf-8").replace(" - review: task", " - review"), encoding="utf-8")
        self.assertEqual(sorted(self.parsed()), [T1, T2, T3])
        was = {p.name: p.read_bytes() for p in self.w.iterdir()}
        for call in (
            lambda: self.task(4, "d/w.py"),
            lambda: self.before(2, "d/w.py"),
            lambda: self.p("edit-task", "--stage", "s", "--id", "3", "--depends", "1"),
            lambda: self.p("manual-step", "--stage", "s", "--text", "ask the owner"),
        ):
            rc, _out, err = call()
            self.assertEqual(rc, 2, err)
            self.assertIn(f"{T1}, {T2}, {T3}", err)
            self.assertIn("- review: task", err)
            self.assertEqual({p.name: p.read_bytes() for p in self.w.iterdir()}, was)

    def parsed(self):
        return {t["id"]: t.get("depends", []) for t in parse_tasks(str(self.w / "TASKS.md"))}

    def log(self, *events):
        (self.w / "orch.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")

    def test_new_form_stage_holds_no_wave_text(self):
        self.chain()
        self.before(2, "e/v.py")
        self.assertNotIn("wave", (self.w / "TASKS.md").read_text(encoding="utf-8").lower())
        for f in self.w.glob("task-*.md"):
            self.assertNotIn("Wave:", f.read_text(encoding="utf-8"))

    def test_renumbers_later_tasks_files_depends_and_graph(self):
        self.chain()
        rc, out, _ = self.before(2, "a/x.py")  # overlaps task-1: the new task depends on it
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.parsed(), {T1: [], T2: [T1], T3: [T1, T2], T4: [T3]})  # the renamed task-2 gains the edge on the new task-2
        self.assertIn(f"# {T3}: Do 2", (self.w / f"{T3}.md").read_text(encoding="utf-8"))
        self.assertIn(f"# {T2}: New", (self.w / f"{T2}.md").read_text(encoding="utf-8"))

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
        self.assertEqual(self.parsed(), {T1: [], T2: [T4], T3: [], T4: []})

    def test_started_target_gets_no_edge_and_lists_started_tasks(self):
        self.chain()
        self.log({"ev": "dispatch", "task": "task-1", "id": "a1"}, {"ev": "dispatch", "task": "task-2", "id": "a2"})
        rc, out, _ = self.before(2, "b/y.py")  # overlaps task-2, which has started: the new task depends on it
        self.assertEqual(rc, 0, out)
        self.assertIn(f"takes the next free id and task-2 does not wait for it; started before it: {T1}, {T2}", out)
        self.assertEqual(self.parsed(), {T1: [], T2: [T1], T3: [T2], T4: [T2]})  # task-2 keeps its id and gets no edge on the new task

    def test_insert_onto_started_target_depends_on_the_overlapping_started_task(self):
        self.chain()
        self.log(
            {"ev": "dispatch", "task": "task-1", "id": "a1"}, {"ev": "dispatch", "task": "task-2", "id": "a2"}, {"ev": "dispatch", "task": "task-3", "id": "a3"}
        )
        rc, out, err = self.before(3, "a/x.py")  # overlaps task-1, which has started: the new task depends on it
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.parsed()[T4], [T1])
        self.assertIn(f"takes the next free id and task-3 does not wait for it; started before it: {T1}, {T2}, {T3}", out)

    def test_lower_conflict_through_a_later_task_closes_no_cycle(self):
        self.task(1, "p.py")
        self.task(2, "b/y.py")
        self.task(3, "q.py")
        self.assertEqual(self.p("edit-task", "--stage", "s", "--id", "1", "--depends", "3")[0], 0)  # task-1 waits for task-3
        rc, out, _ = self.before(2, "p.py, q.py")  # the new task overlaps task-1 (lower) and task-3 (later, but ordered before task-1)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.parsed(), {T1: [T4], T2: [T1], T3: [T2], T4: []})  # an edge from task-4 back to the new task would close a cycle: none

    def test_adding_a_task_with_depends_on_sharing_tasks_is_accepted(self):
        self.assertEqual(self.task(1, "data/k.jsonl (rows)")[0], 0)
        self.assertEqual(self.task(2, "data/k.jsonl (rows)")[0], 0)  # a shared (rows) file gets no edge
        rc, _, err = self.task(3, "data/k.jsonl", depends="1")  # the whole file shares with task-1: depends orders it
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.parsed()[T3], [T1, T2])  # the sharing task-2 is also a dependency: derived from the shared path

    def test_a_started_step_that_is_not_a_task_does_not_break_the_note(self):
        self.chain()
        self.log({"ev": "skip", "task": "final-test"}, {"ev": "dispatch", "task": "task-1", "id": "a1"}, {"ev": "dispatch", "task": "task-2", "id": "a2"})
        rc, out, err = self.before(2, "b/y.py")  # overlaps task-2: the new task depends on it
        self.assertEqual(rc, 0, err)
        self.assertIn(f"started before it: {T1}, {T2}", out)
        self.assertNotIn("final-test", out)

    def test_started_dependent_keeps_its_depends_and_is_not_refused(self):
        self.chain()
        self.log({"ev": "dispatch", "task": "task-3", "id": "a1"})
        rc, _, err = self.before(2, "n/new.py")  # no overlap: the depends graph alone decides, so nothing is refused
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.parsed()[T4], [])
        self.assertEqual(self.parsed()[T3], [T2])  # the started task keeps its id and its depends

    def test_cycle_unknown_and_overlap_rejected(self):
        self.chain()
        rc, _, err = self.before(1, "n/new.py", depends="3")
        self.assertEqual((rc, "cycle" in err), (2, True))
        self.assertEqual(self.before(2, "n/new.py", depends="9")[0], 2)
        self.assertEqual(self.before(9, "n/new.py")[0], 2)
        self.task(4, "d/q.py")
        rc, _, err = self.before(4, "a/x.py", depends="1")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.parsed()[T4], [T1])  # task-4 is the new task; the old task-4 moved to task-5
        self.assertEqual(sorted(self.parsed()), [T1, T2, T3, T4, T5])

    def test_check_runs_on_the_result(self):
        self.chain()
        rc, out, _ = self.before(3, ", ".join(f"p/f{i}.py" for i in range(30)))
        self.assertEqual(rc, 2)
        self.assertIn(T3, out)

    def test_insert_reloads_the_list_and_dispatches_the_new_task_first(self):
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
        self.assertEqual(self.before(2, "a/x.py")[0], 0)  # overlaps task-1, which is done: the new task is ready; task-2 has not started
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


def _run(d, *argv):
    """-> (rc, stdout, stderr) of one cs-plan command on the stage folder of D."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = cli_plan.main([*argv, "--dir", d])
    return rc, out.getvalue(), err.getvalue()


class OldFormEdits(unittest.TestCase):
    """An old-form stage (wave tokens, Graph text, no Graph: depends header) edited in place: no header, no wave on a new task, no renumber."""

    def setUp(self):
        isolate_cwd(self)
        self.d = tracked_mkdtemp()
        subprocess.run(["git", "-C", self.d, "init", "-q"], check=True)
        self.w = Path(self.d, ".work", "s")
        Path(self.d, "pipeline.json").write_text(json.dumps({"gate": False, "testrun": False, "qualityrun": False}), encoding="utf-8")
        _run(self.d, "stage-init", "--stage", "s", "--goal", "g", "--flags", FLAGS)
        for n, path in ((1, "a/x.py"), (2, "b/y.py"), (3, "c/z.py")):
            _run(self.d, "task", "--stage", "s", "--id", str(n), "--title", f"Do {n}", "--paths", path, "--test", "echo ok", "--done", "ok")
        lines = ["# Stage: s", "Goal: g", f"flags: {FLAGS}", "", "## Tasks"]
        lines += [f"- {t} Do {n} - review: wave W{n}" for n, t in ((1, T1), (2, T2), (3, T3))]
        lines += ["", "## Graph", "wave 1: task-1 | wave 2: task-2 | wave 3: task-3", ""]
        (self.w / "TASKS.md").write_text("\n".join(lines), encoding="utf-8")

    def engine(self):
        """-> {task id: ids it waits for}, the view the engine takes of the old form (waves for a plan with no Depends lines)."""
        return graph_legacy.effective_depends(parse_tasks(str(self.w / "TASKS.md")))

    def first_wave_members(self):
        evs = [{"ev": EV_DISPATCH, "task": f"{MERGE_STEP_PREFIX}1"}]
        return [b.members for b in graph_legacy.merge_batches(evs, parse_tasks(str(self.w / "TASKS.md")))]

    def test_task_added_to_old_form_has_no_wave_and_keeps_the_graph(self):
        rc, out, err = _run(self.d, "task", "--stage", "s", "--id", "4", "--title", "Do 4", "--paths", "d/w.py", "--test", "echo ok", "--done", "ok")
        self.assertEqual(rc, 0, out + err)
        text = (self.w / "TASKS.md").read_text(encoding="utf-8")
        self.assertIn(f"- {T4} Do 4 - review: task\n", text)
        self.assertIn(f"- {T1} Do 1 - review: wave W1\n", text)
        self.assertIn("wave 1: task-1 | wave 2: task-2 | wave 3: task-3", text)
        self.assertNotIn("Graph: depends", text)
        self.assertNotIn("Wave:", (self.w / f"{T4}.md").read_text(encoding="utf-8"))

    def test_edit_depends_on_old_form_keeps_every_other_engine_depends(self):
        before = self.engine()
        rc, out, err = _run(self.d, "edit-task", "--stage", "s", "--id", "3", "--depends", "1")
        self.assertEqual(rc, 0, out + err)
        after = self.engine()
        self.assertEqual(after[T1], before[T1])
        self.assertEqual(after[T2], before[T2])
        self.assertEqual(set(after[T3]), {T1, T2})

    def test_before_on_old_form_never_renumbers(self):
        rc, out, err = _run(self.d, "task", "--stage", "s", "--before", "2", "--title", "New", "--paths", "e/v.py", "--test", "echo ok", "--done", "ok")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("# task-2: Do 2", (self.w / "task-2.md").read_text(encoding="utf-8"))
        self.assertIn(f"# {T4}: New", (self.w / f"{T4}.md").read_text(encoding="utf-8"))
        self.assertEqual(set(self.engine()), {T1, T2, T3, T4})
        self.assertIn(T4, self.engine()[T2])

    def test_wave_one_members_do_not_change_after_old_form_edits(self):
        before = self.first_wave_members()
        _run(self.d, "task", "--stage", "s", "--id", "4", "--title", "Do 4", "--paths", "d/w.py", "--test", "echo ok", "--done", "ok")
        _run(self.d, "edit-task", "--stage", "s", "--id", "3", "--depends", "1")
        _run(self.d, "task", "--stage", "s", "--before", "2", "--title", "New", "--paths", "e/v.py", "--test", "echo ok", "--done", "ok")
        self.assertEqual(self.first_wave_members(), before)
