"""pipeline.graph: worktree-mode script merge ladder, manual steps, index refresh warning, PR steps."""

import io
import json
import os
import shlex
import subprocess
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import driver_reexec, graph, graph_batch, graph_merge_fix, graph_merge_steps, graph_retro
from pipeline.configuration import DONE, MERGE_CONFLICT_MARK, MERGE_RED_MARK, REEXEC_ENV, REPORT_WRITE_CMD
from pipeline.configuration.paths import TOOLS_DIR
from pipeline.util import paths, read_jsonl
from tests.support.graph_units import NOFLAGS, Base, done, ev, passed

# task ids as constants: a job worktree path holds its task name, so asserts read exact argument tokens, never a substring of the prompt
T1, T2, T3, T4 = "task-1", "task-2", "task-3", "task-4"


def tasks_arg(prompt):
    """The ids after --tasks in a dispatch prompt (exact tokens, comma-split)."""
    args = shlex.split(prompt)
    return args[args.index("--tasks") + 1].split(",")


class ScriptMerge(Base):
    def setUp(self):
        super().setUp()
        self.patch(graph_merge_steps, "_has_job_branches", return_value=True)
        self.patch(graph, "job_info", return_value={"branch": "job/t", "repos": {"main": "/p"}})
        self.patch(graph_merge_steps, "job_info", return_value={"branch": "job/t", "repos": {"main": "/p"}})
        self.patch(graph_merge_fix, "job_info", return_value={"branch": "job/t", "repos": {"main": "/p"}})  # the superset check reads it here
        self.patch(graph, "_unmerged_done", return_value=[])  # the merge ladder is under test here, not the done-but-unmerged check (LateMerge covers it)
        self.patch(graph_merge_steps, "run_index", return_value=0)

    def one(self):
        (d,) = graph.decide(self.a)["dispatches"]
        return d

    def test_ladder_script_fail_sonnet_fix_script_again(self):
        self.tasks(NOFLAGS + " no-index")
        self.log(*passed("task-1", "a1"))
        d = self.one()
        self.assertEqual((d["task"], d["agent"], d["why"]), ("merge-b1", "script", "merge by script"))
        self.assertIn("merge_wave.py", d["prompt"])
        self.assertEqual(tasks_arg(d["prompt"]), [T1])
        self.assertIn(f"--dir {os.path.abspath(self.d)} --stage s", d["prompt"])
        self.log(*done("merge-b1", "a3", "script", "FAIL", "m1.md"))
        d = self.one()
        self.assertEqual((d["task"], d["agent"], d["model"], d["why"]), ("merge-fix-b1", "merger", "sonnet", "script merge said FAIL"))
        self.assertIn("CONFLICT-RESOLVE MODE", d["prompt"])
        self.assertIn("read m1.md", d["prompt"])
        self.assertIn("Read then Edit", d["prompt"])  # B3: the resolver path is named, no improvised helper scripts
        self.assertIn("never write helper scripts", d["prompt"])
        self.log(*done("merge-fix-b1", "a4", "merger"))
        d = self.one()
        self.assertEqual((d["task"], d["agent"], d["why"]), ("merge-b1-2", "script", "merge by script, after the fix"))

    def test_red_gate_dispatches_fix_gate_dev_then_remerges(self):
        self.tasks(NOFLAGS + " no-index")
        rep = self.w / "m1.md"
        rep.write_text(f"VERDICT: FAIL\n{MERGE_RED_MARK} (branches kept)\nvalidate: warnings\n", encoding="utf-8")
        self.log(*passed("task-1", "a1"), *done("merge-b1", "a3", "script", "FAIL", str(rep)))
        d = self.one()
        self.assertEqual((d["task"], d["agent"], d["model"]), ("fix-gate-b1", "dev", "haiku"))
        self.assertIn(str(rep), d["prompt"])
        self.assertIn(f"`{REPORT_WRITE_CMD} <<", d["prompt"])
        self.assertNotIn("merge-fix-b1", [e["task"] for e in self.evs])
        self.log(*done("fix-gate-b1", "a4", "dev"))
        d = self.one()
        self.assertEqual((d["task"], d["agent"]), ("merge-b1-g1", "script"))

    def test_red_gate_second_fix_is_sonnet_then_lead(self):
        self.tasks(NOFLAGS + " no-index")
        rep = self.w / "m1.md"
        rep.write_text(f"VERDICT: FAIL\n{MERGE_RED_MARK} (branches kept)\n", encoding="utf-8")
        self.log(*passed("task-1", "a1"), *done("merge-b1", "a3", "script", "FAIL", str(rep)), *done("fix-gate-b1", "a4", "dev"))
        self.log(*done("merge-b1-g1", "a5", "script", "FAIL", str(rep)))
        d = self.one()
        self.assertEqual((d["task"], d["model"]), ("fix-gate-b1-2", "sonnet"))
        self.log(*done("fix-gate-b1-2", "a6", "dev"), *done("merge-b1-g2", "a7", "script", "FAIL", str(rep)))
        r = graph.decide(self.a)
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("merge-b1", r["message"])

    def red_merge(self, *more):
        self.tasks(NOFLAGS + " no-index")
        rep = self.w / "m1.md"
        rep.write_text(f"VERDICT: FAIL\n{MERGE_RED_MARK} (branches kept)\n", encoding="utf-8")
        self.log(*passed("task-1", "a1"), *done("merge-b1", "a3", "script", "FAIL", str(rep)), *more)

    def test_green_remerge_after_fix_lets_the_wave_go_on(self):
        self.red_merge(*done("fix-gate-b1", "a4", "dev"), *done("merge-b1-g1", "a5", "script", "DONE"))
        self.assertNotEqual(graph.decide(self.a).get("action"), "ask_main")

    def test_red_gate_fix_blocked_goes_to_sonnet(self):
        self.red_merge(*done("fix-gate-b1", "a4", "dev", "BLOCKED"))
        d = self.one()
        self.assertEqual((d["task"], d["model"]), ("fix-gate-b1-2", "sonnet"))
        self.assertTrue(d["why"].startswith("E1(d)"))  # the Sonnet fix names its E1 event

    def test_red_gate_first_fix_is_haiku_with_plain_why(self):
        self.red_merge()
        d = self.one()
        self.assertEqual((d["task"], d["model"]), ("fix-gate-b1", "haiku"))
        self.assertEqual(d["why"], "merge gate red")

    def test_conflict_on_remerge_after_fix_goes_to_the_merger(self):
        rep2 = self.w / "m2.md"
        rep2.write_text(f"VERDICT: FAIL\ntask-1: {MERGE_CONFLICT_MARK}\n", encoding="utf-8")
        self.red_merge(*done("fix-gate-b1", "a4", "dev"), *done("merge-b1-g1", "a5", "script", "FAIL", str(rep2)))
        d = self.one()
        self.assertEqual((d["task"], d["agent"], d["model"]), ("merge-fix-b1", "merger", "sonnet"))
        self.assertIn("read " + str(rep2), d["prompt"])
        self.log(*done("merge-fix-b1", "a6", "merger"))
        self.assertEqual(self.one()["task"], "merge-b1-2")

    def test_red_gate_step_list_fix_then_sonnet_then_lead(self):
        # exact order for a red gate with no conflict: dev Haiku -> script g1 -> dev Sonnet -> script g2 -> lead
        self.red_merge()
        seq = []
        for i, verdict in enumerate(("DONE", "FAIL", "DONE", "FAIL"), 4):
            d = self.one()
            seq.append((d["task"], d["agent"], d["model"]))
            self.log(*done(d["task"], f"s{i}", d["agent"], verdict, str(self.w / "m1.md")))
        self.assertEqual(
            seq,
            [
                ("fix-gate-b1", "dev", "haiku"),
                ("merge-b1-g1", "script", None),
                ("fix-gate-b1-2", "dev", "sonnet"),
                ("merge-b1-g2", "script", None),
            ],
        )
        self.assertEqual(graph.decide(self.a)["action"], "ask_main")
        self.assertNotIn("merge-fix-b1", [e["task"] for e in self.evs])

    def test_conflict_resolved_then_red_remerge_goes_to_fix_gate(self):
        # wave 1 shape: conflict -> merge-fix-b1 (Sonnet) -> merge-b1-2 red -> fix-gate dev, not the lead
        self.tasks(NOFLAGS + " no-index")
        rep1 = self.w / "m1.md"
        rep1.write_text(f"VERDICT: FAIL\ntask-1: {MERGE_CONFLICT_MARK}\n", encoding="utf-8")
        rep3 = self.w / "m3.md"
        rep3.write_text(f"VERDICT: FAIL\n{MERGE_RED_MARK} (branches kept)\n", encoding="utf-8")
        self.log(*passed("task-1", "a1"), *done("merge-b1", "a3", "script", "FAIL", str(rep1)))
        self.assertEqual((self.one()["task"], self.one()["agent"]), ("merge-fix-b1", "merger"))
        self.log(*done("merge-fix-b1", "a4", "merger"), *done("merge-b1-2", "a5", "script", "FAIL", str(rep3)))
        d = self.one()
        self.assertEqual((d["task"], d["agent"], d["model"]), ("fix-gate-b1", "dev", "haiku"))
        self.log(*done("fix-gate-b1", "a6", "dev"), *done("merge-b1-g1", "a7", "script", "DONE"))
        self.assertNotEqual(graph.decide(self.a).get("action"), "ask_main")

    def test_non_red_fail_after_merge_fix_goes_to_second_merger_not_fix_gate(self):
        """merge_fix_tries 2 (default): a conflict FAIL after the first merger round gets the second merger round, never a fix-gate dev."""
        rep2 = self.w / "m2.md"
        rep2.write_text(f"VERDICT: FAIL\ntask-1: {MERGE_CONFLICT_MARK}\n", encoding="utf-8")
        self.red_merge(*done("fix-gate-b1", "a4", "dev"), *done("merge-b1-g1", "a5", "script", "FAIL", str(rep2)))
        self.log(*done("merge-fix-b1", "a6", "merger"), *done("merge-b1-2", "a7", "script", "FAIL", str(rep2)))
        r = graph.decide(self.a)
        (d,) = r["dispatches"]
        self.assertEqual((d["task"], d["agent"]), ("merge-fix-b1-2", "merger"))
        self.assertNotIn("fix-gate-b1-2", [e["task"] for e in self.evs])

    def test_conflict_only_setting_sends_non_conflict_fail_to_lead(self):
        self.cfg(merge_fix_conflict_only=True)
        self.tasks(NOFLAGS + " no-index")
        rep = self.w / "m1.md"
        rep.write_text("VERDICT: FAIL\ntask-1: git exploded\n", encoding="utf-8")
        self.log(*passed("task-1", "a1"), *done("merge-b1", "a3", "script", "FAIL", str(rep)))
        r = graph.decide(self.a)
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("no conflict", r["message"])
        self.assertNotIn("merge-fix-b1", [e["task"] for e in self.evs])

    def test_conflict_only_setting_still_fixes_a_real_conflict(self):
        self.cfg(merge_fix_conflict_only=True)
        self.tasks(NOFLAGS + " no-index")
        rep = self.w / "m1.md"
        rep.write_text(f"VERDICT: FAIL\ntask-1: {MERGE_CONFLICT_MARK}, main checkout reset\n", encoding="utf-8")
        self.log(*passed("task-1", "a1"), *done("merge-b1", "a3", "script", "FAIL", str(rep)))
        self.assertEqual(self.one()["task"], "merge-fix-b1")

    def test_without_the_setting_any_non_red_fail_still_goes_to_the_merger(self):
        self.tasks(NOFLAGS + " no-index")
        rep = self.w / "m1.md"
        rep.write_text("VERDICT: FAIL\ntask-1: git exploded\n", encoding="utf-8")
        self.log(*passed("task-1", "a1"), *done("merge-b1", "a3", "script", "FAIL", str(rep)))
        self.assertEqual(self.one()["task"], "merge-fix-b1")

    def test_merge_fix_skipped_when_branches_already_merged_by_hand(self):
        self.tasks(NOFLAGS + " no-index")
        self.log(*passed("task-1", "a1"), *done("merge-b1", "a3", "script", "FAIL", "m1.md"))
        self.patch(graph_merge_fix, "already_merged", return_value=True)  # the merger path reads it in graph_merge_fix
        d = self.one()
        self.assertEqual((d["task"], d["agent"]), ("merge-b1-2", "script"))

    def test_already_merged_task_skips_merger_even_with_conflict_only_setting(self):
        self.cfg(merge_fix_conflict_only=True)
        self.tasks(NOFLAGS + " no-index")
        rep = self.w / "m1.md"
        rep.write_text("VERDICT: FAIL\ntask-1: git exploded\n", encoding="utf-8")
        self.log(*passed("task-1", "a1"), *done("merge-b1", "a3", "script", "FAIL", str(rep)))
        self.patch(graph_merge_fix, "already_merged", return_value=True)  # the merger path reads it in graph_merge_fix
        d = self.one()
        self.assertEqual((d["task"], d["agent"]), ("merge-b1-2", "script"))

    def test_script_done_skips_the_fix_and_dispatches_the_next_wave(self):
        self.tasks()
        rep = self.w / "m1.md"
        rep.write_text("VERDICT: DONE\n", encoding="utf-8")
        self.log(*passed("task-1", "a1"), *done("merge-b1", "a3", "script", "DONE", str(rep)))
        self.patch(graph_merge_fix, "already_merged", return_value=False)  # a DONE must not reach the merger path
        r = graph.decide(self.a)
        self.assertEqual([d["task"] for d in r["dispatches"]], [T2])

    def test_script_merge_done_returns_none_without_fix(self):
        # direct call: decide() returns early on a DONE merge, so the script route's own DONE guard is only seen here
        self.tasks()
        rep = self.w / "m1.md"
        rep.write_text("VERDICT: DONE\n", encoding="utf-8")
        self.log(*passed("task-1", "a1"), *done("merge-b1", "a3", "script", "DONE", str(rep)))
        self.patch(graph_merge_fix, "already_merged", return_value=False)
        evs = read_jsonl(paths(self.a)[1])
        members = [{"id": T1}]
        self.assertIsNone(graph_merge_steps._script_merge(self.a, evs, members, "b1", 0, []))

    def test_script_blocked_asks_lead(self):
        self.tasks()
        self.log(*passed("task-1", "a1"), *done("merge-b1", "a3", "script", "BLOCKED", "m.md"))
        r = graph.decide(self.a)
        self.assertEqual(r["action"], "ask_main")

    def test_manual_step_waits_for_skip(self):
        self.patch(graph_batch, "tasks_merged", return_value=True)  # no merge step (no-merge): the work of task-1 is in the stage branch
        (self.w / "TASKS.md").write_text(
            "| task | what | owner | price | review |\n|---|---|---|---|---|\n| task-1 | a | dev | 1 | task |\n"
            "- [ ] ops-1 manual: rotate the key - depends: task-1\n\n## Graph\nGraph: depends\nflags: no-merge no-test no-audit no-retro no-index no-push no-clean no-release\n",
            encoding="utf-8",
        )
        self.log(*passed("task-1", "a1"))
        r = graph.decide(self.a)
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("manual step ops-1: rotate the key", r["message"])
        self.assertIn("`orch.py skip --step ops-1` (stage s)", r["message"])
        self.log(ev("skip", "ops-1"))
        self.assertEqual(graph.decide(self.a)["action"], "done")


class SupersetStep(Base):
    """_superset_step: the event merge and the script merge share one superset route; each keeps its own step id."""

    def setUp(self):
        super().setUp()
        self.tasks()
        self.log(*done("merge-fix-b1", "a2", "merger"))  # the merge-fix report the superset check reads
        self.members = [{"id": T1}]

    def superset(self, value):
        self.patch(graph_merge_fix, "_superset", return_value=value)

    def log_lines(self):
        return read_jsonl(paths(self.a)[1])

    def test_event_merge_records_the_superset_as_done(self):
        self.superset(True)
        self.assertEqual(graph_merge_fix.superset_step(self.a, self.evs, self.members, "b1", 3), (True, None))
        (rec,) = [e for e in self.log_lines() if e.get("id") == "superset-merge-b1-3"]
        self.assertEqual((rec["task"], rec["verdict"], rec["why"]), ("merge-b1", DONE, "superset"))

    def test_script_merge_runs_its_script_step_on_superset(self):
        self.superset(True)
        done_, r = graph_merge_fix.superset_step(self.a, self.evs, self.members, "b1", 3, "", "merge-cmd")
        self.assertTrue(done_)
        (d,) = r["dispatches"] if r else []  # None (no script step) fails the unpack
        self.assertEqual((d["task"], d["agent"], d["why"]), ("merge-b1-2", "script", "merge by script, the stage holds the job"))

    def test_no_superset_leaves_both_routes_alone(self):
        self.superset(False)
        before = len(self.log_lines())
        self.assertEqual(graph_merge_fix.superset_step(self.a, self.evs, self.members, "b1", 3), (False, None))
        self.assertEqual(len(self.log_lines()), before)


class IndexAndPr(Base):
    def test_run_index_failure_returns_1_and_warns(self):
        err = io.StringIO()
        with mock.patch.object(graph_merge_steps, "run_py", side_effect=OSError("nope")), redirect_stderr(err):
            self.assertEqual(graph_merge_steps.run_index(self.a), 1)
        self.assertIn("index refresh failed: nope", err.getvalue())
        self.assertIn("swallowed in graph.run_index: OSError: nope", err.getvalue())
        with mock.patch.object(graph_merge_steps, "run_py", return_value=SimpleNamespace(returncode=0)):
            self.assertEqual(graph_merge_steps.run_index(self.a), 0)

    def test_refresh_index_warns_on_nonzero(self):
        err = io.StringIO()
        with mock.patch.object(graph_merge_steps, "run_index", return_value=3), redirect_stderr(err):
            graph_merge_steps.refresh_index(self.a, "b2")
        self.assertIn("index refresh after batch b2 exited 3", err.getvalue())
        logged = [json.loads(x) for x in (self.w / "orch.jsonl").read_text().splitlines()]
        self.assertEqual((logged[-1]["task"], logged[-1]["rc"]), ("index-b2", 3))

    def test_ask_all_joins_messages(self):
        self.assertEqual(graph.ask_all([{"message": "a"}, {"message": "b"}]), {"action": "ask_main", "message": "a\nb"})

    def test_pr_open_and_push_steps_when_active(self):
        self.cfg(worktrees=False)
        self.tasks(NOFLAGS + " no-index")
        p1 = mock.patch.object(graph.pr_mode, "pr_active", return_value=True)
        p2 = mock.patch.object(graph.pr_mode, "sweep_active", return_value=True)
        p3 = mock.patch.object(graph_merge_steps, "_has_job_branches", return_value=False)
        for p in (p1, p2, p3):
            p.start()
            self.addCleanup(p.stop)
        d = graph.decide(self.a)["dispatches"][0]
        self.assertEqual((d["task"], d["agent"]), ("deps-sweep", "script"))
        self.assertIn("pr_steps.py sweep", d["prompt"])
        self.log(*done("deps-sweep", "a1", "script"))
        d = graph.decide(self.a)["dispatches"][0]
        self.assertNotEqual(d["task"], "pr-open")  # the PR opens at the first push, not at stage start
        self.log(*passed("task-1", "a3"))
        d = graph.decide(self.a)["dispatches"][0]
        self.assertEqual(d["task"], "pr-push-b1")
        self.assertIn("pr_steps.py push", d["prompt"])


def batch_done(task, i, members, role="dev", verdict="DONE"):
    """A batch step's events as the driver logs them: the base dispatch carries the `tasks` the batch covers."""
    return [dict(e, tasks=list(members)) if e["ev"] == "dispatch" else e for e in done(task, i, role, verdict)]


class PartialMerge(Base):
    def test_stuck_task_does_not_stop_merge_of_the_finished_one(self):
        text = """| task | what | owner | price | review |
|---|---|---|---|---|
| task-1 | a | dev | 1 | task |
| task-2 | b | dev | 1 | task |
| task-3 | c | dev | 1 | task |
Depends: task-2

## Graph
Graph: depends
flags: no-test no-audit no-retro no-push no-clean no-index
PRE-APPROVED: master merge
"""
        (self.w / "TASKS.md").write_text(text, encoding="utf-8")
        self.patch(graph, "job_info", return_value={"branch": "b", "repos": {}})
        self.patch(graph_merge_steps, "job_info", return_value={"branch": "b", "repos": {}})
        self.patch(graph_merge_fix, "job_info", return_value={"branch": "b", "repos": {}})  # the superset check reads it here
        self.log(*passed("task-1", "a1"), *done("task-2", "a3", "dev", "BLOCKED", "x.md"))
        r = graph.decide(self.a)
        self.assertEqual(r["action"], "dispatch")
        (d,) = r["dispatches"]
        self.assertEqual(d["task"], "merge-b1")  # the batch takes the passed task; its members are fixed on the dispatch
        self.assertEqual(tasks_arg(d["prompt"]), [T1])
        # merged: the stuck task and its dependent are reported together
        self.log(*batch_done("merge-b1", "a5", [T1], "script"))
        r = graph.decide(self.a)
        self.assertEqual(r["action"], "ask_main")
        self.assertIn(f"held back by them, not started: {T3}", r["message"])

    def test_conflict_in_the_partial_merge_gets_a_merger_fix_before_the_lead(self):
        text = """| task | what | owner | price | review |
|---|---|---|---|---|
| task-1 | a | dev | 1 | task |
| task-2 | b | dev | 1 | task |
| task-3 | c | dev | 1 | task |
Depends: task-2

## Graph
Graph: depends
flags: no-test no-audit no-retro no-push no-clean no-index
"""
        (self.w / "TASKS.md").write_text(text, encoding="utf-8")
        self.patch(graph, "job_info", return_value={"branch": "b", "repos": {}})
        self.patch(graph_merge_steps, "job_info", return_value={"branch": "b", "repos": {}})
        self.patch(graph_merge_fix, "job_info", return_value={"branch": "b", "repos": {}})  # the superset check reads it here
        self.log(*passed("task-1", "a1"), *done("task-2", "a3", "dev", "BLOCKED", "x.md"), *batch_done("merge-b1", "a5", [T1], "script", "FAIL"))
        d = graph.decide(self.a)["dispatches"][0]
        self.assertEqual(
            (d["task"], d["agent"], d["model"]), ("merge-fix-b1", "merger", "sonnet")
        )  # the batch ladder: one Sonnet merger fix before the lead is asked
        self.log(*done("merge-fix-b1", "a6", "merger"))
        d = graph.decide(self.a)["dispatches"][0]
        self.assertEqual(d["task"], "merge-b1-2")
        self.log(*done("merge-b1-2", "a7", "script"))
        r = graph.decide(self.a)
        self.assertEqual(r["action"], "ask_main")
        self.assertIn(f"held back by them, not started: {T3}", r["message"])


class JobBranches(Base):
    def git(self, *a, cwd=None):
        subprocess.run(["git", "-C", cwd or self.d, "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)

    def test_only_work_branch_means_nothing_to_merge_extra_branch_means_merge(self):
        self.cfg(branch_work="dev", branch_release="dev")
        self.git("init", "-q", "-b", "dev")
        Path(self.d, "f").write_text("x")
        self.git("add", "f")
        self.git("commit", "-qm", "i")
        self.assertFalse(graph_merge_steps._has_job_branches(self.a))
        self.git("branch", "job/s-task-1")
        self.assertTrue(graph_merge_steps._has_job_branches(self.a))

    def test_no_git_repo_or_unrunnable_git_lets_the_merger_look(self):
        self.cfg(branch_work="dev", branch_release="dev")
        self.assertTrue(graph_merge_steps._has_job_branches(self.a))
        self.git("init", "-q", "-b", "dev")
        with mock.patch.object(graph_merge_steps.subprocess, "run", side_effect=OSError):
            self.assertTrue(graph_merge_steps._has_job_branches(self.a))

    def test_nested_repo_with_extra_branch_counts(self):
        self.cfg(branch_work="dev", branch_release="dev")
        sub = Path(self.d, "course")
        sub.mkdir()
        self.git("init", "-q", "-b", "dev", cwd=str(sub))
        (sub / "f").write_text("x")
        self.git("add", "f", cwd=str(sub))
        self.git("commit", "-qm", "i", cwd=str(sub))
        self.assertFalse(graph_merge_steps._has_job_branches(self.a))
        self.git("branch", "job/x", cwd=str(sub))
        self.assertTrue(graph_merge_steps._has_job_branches(self.a))


class FinishPhase(Base):
    def test_feature_retro_step_runs_in_the_finish_phase(self):
        self.tasks("no-merge no-test no-audit no-index no-push no-clean")
        self.log(*passed("task-1", "a1"), *passed("task-2", "a3"), *done("retro-numbers", "a5", "script", "DONE"))
        with (
            mock.patch.object(graph, "is_finish_phase", return_value=True),
            mock.patch.object(graph_retro, "is_finish_phase", return_value=True),
            mock.patch.object(graph, "earlier_phase_tasks_mds", return_value=[]),
        ):
            (d,) = graph.decide(self.a)["dispatches"]
        self.assertEqual((d["task"], d["agent"]), ("feature-retro", "script"))
        self.assertIn("feature_retro.py --feature-dir .work/", d["prompt"])
        self.assertIn("--out .work/s/feature-problems.md", d["prompt"])
        self.assertNotIn("--lead-log", d["prompt"])  # no lead log known: nothing passed

    def _feature_retro_prompt(self):
        self.tasks("no-merge no-test no-audit no-index no-push no-clean")
        self.log(*passed("task-1", "a1"), *passed("task-2", "a3"), *done("retro-numbers", "a5", "script", "DONE"))
        with (
            mock.patch.object(graph, "is_finish_phase", return_value=True),
            mock.patch.object(graph_retro, "is_finish_phase", return_value=True),
            mock.patch.object(graph, "earlier_phase_tasks_mds", return_value=[]),
        ):
            (d,) = graph.decide(self.a)["dispatches"]
        return d["prompt"]

    def test_feature_retro_gets_lead_log_from_env(self):
        from pipeline.configuration import ENV_LEAD_LOG

        with mock.patch.dict(os.environ, {ENV_LEAD_LOG: f"/x/a b.jsonl{os.pathsep}/x/c.jsonl"}):
            prompt = self._feature_retro_prompt()
        self.assertIn("--lead-log '/x/a b.jsonl' --lead-log /x/c.jsonl", prompt)

    def test_feature_retro_gets_lead_log_from_pipeline_json(self):
        with open(os.path.join(self.d, "pipeline.json"), "w") as fh:
            json.dump({"lead_log": ["/x/lead.jsonl"]}, fh)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PIPELINE_LEAD_LOG", None)
            prompt = self._feature_retro_prompt()
        self.assertIn("--lead-log /x/lead.jsonl", prompt)


class ReexecAfterMerge(unittest.TestCase):
    """request_reexec + reexec_now with fakes: no real git, no real exec."""

    def setUp(self):
        driver_reexec.PENDING.clear()
        self.addCleanup(driver_reexec.PENDING.clear)

    def run_reexec(self, files, environ=None):
        calls = []
        env = {} if environ is None else environ

        def fake_changed(repo):
            return "sha-new", files

        def fake_exec(argv, environ):
            calls.append((argv, dict(environ)))

        requested = driver_reexec.request_reexec("/repo", changed=fake_changed, environ=env)
        ran = driver_reexec.reexec_now(environ=env, execute=fake_exec, argv=["cs-wave"]) if requested else False
        return requested and ran, calls, env

    def test_tools_changed_reexecs_once_with_marker(self):
        done_re, calls, env = self.run_reexec([os.path.join(TOOLS_DIR, "pipeline", "graph.py")])
        self.assertTrue(done_re)
        self.assertEqual(calls, [(["cs-wave"], {REEXEC_ENV: "sha-new"})])
        self.assertEqual(env[REEXEC_ENV], "sha-new")
        self.assertFalse(driver_reexec.reexec_now(environ=env, execute=lambda a, e: calls.append(a), argv=["cs-wave"]))

    def test_docs_only_change_does_not_reexec(self):
        done_re, calls, _ = self.run_reexec(["/repo/docs/README.md"])
        self.assertFalse(done_re)
        self.assertEqual(calls, [])
        self.assertFalse(driver_reexec.reexec_pending())

    def test_marker_with_same_sha_does_not_reexec(self):
        done_re, calls, _ = self.run_reexec([os.path.join(TOOLS_DIR, "pipeline", "graph.py")], {REEXEC_ENV: "sha-new"})
        self.assertFalse(done_re)
        self.assertEqual(calls, [])

    def test_tools_path_prefix_only_is_not_tools_dir(self):
        done_re, calls, _ = self.run_reexec([TOOLS_DIR + "-old/graph.py"])
        self.assertFalse(done_re)
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
