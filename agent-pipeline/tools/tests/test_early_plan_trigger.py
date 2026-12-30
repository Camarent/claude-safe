"""early_plan_tree: a detached worktree at a fixed commit, its scratch layout and its cleanup, and testrun_stage built from a ref.
Synthetic git repos under a temp dir; HOME points at a temp dir for every child, so no real home is read or written."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from typing import cast
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from localmodel import plan_context
from pipeline import (
    cli_feature,
    cli_orch,
    driver_reexec,
    early_plan_child,
    early_plan_state,
    early_plan_tree,
    early_plan_trigger,
    graph,
    plan_check_stage,
    plan_run_lock,
    plan_testrun,
)
from pipeline.configuration import (
    EARLY_PLAN_FAILED,
    EARLY_PLAN_LOG,
    EARLY_PLAN_PLANNED,
    EARLY_PLAN_PLANNING,
    EARLY_PLAN_SETTING,
    ENV_NO_CONTEXT,
    LOCAL_CONFIG_FILE,
    WORK_DIR,
    project,
    work_branch,
)
from pipeline.configuration.verdicts import PLAN_REVIEWER
from pipeline.ctx import Ctx
from pipeline.run import Run
from pipeline.util import read_jsonl

TASK_1 = "task-1"
CHILD_PID = 4343  # the pid a fake spawner reports for its planner child
FIRST_FILE = "f.txt"
LATER_FILE = "g.txt"


def git(repo, *args) -> str:
    """Run git in REPO with the test identity; -> stdout."""
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True).stdout.strip()


def make_repo(path) -> str:
    """A git repo at PATH with one commit that holds FIRST_FILE; -> the commit id."""
    os.makedirs(path, exist_ok=True)
    git(path, "init", "-q")
    git(path, "config", "user.email", "t@t")
    git(path, "config", "user.name", "t")
    with open(os.path.join(path, FIRST_FILE), "w") as f:
        f.write("first\n")
    git(path, "add", FIRST_FILE)
    git(path, "commit", "-qm", "first")
    return git(path, "rev-parse", "HEAD")


def add_later_commit(path) -> None:
    """Commit LATER_FILE on top of the repo at PATH: the commit a tree at the first commit must not hold."""
    with open(os.path.join(path, LATER_FILE), "w") as f:
        f.write("later\n")
    git(path, "add", LATER_FILE)
    git(path, "commit", "-qm", "later")


class TreeAtCommit(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-tree-")
        self.addCleanup(shutil.rmtree, self.root, True)
        home = tempfile.mkdtemp(prefix="synthetic-home-")
        self.addCleanup(shutil.rmtree, home, True)
        patcher = mock.patch.dict(os.environ, {"HOME": home})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.repo = os.path.join(self.root, "repo")
        self.first = make_repo(self.repo)
        add_later_commit(self.repo)

    def worktrees(self) -> list[str]:
        return git(self.repo, "worktree", "list").splitlines()

    def test_tree_holds_the_commit_not_the_later_head(self):
        with early_plan_tree.early_plan_tree(self.repo, self.first) as cwd:
            self.assertTrue(os.path.isfile(os.path.join(cwd, FIRST_FILE)))
            self.assertFalse(os.path.exists(os.path.join(cwd, LATER_FILE)))

    def test_work_dir_link_lands_task_files_in_the_main_work_dir(self):
        with early_plan_tree.early_plan_tree(self.repo, self.first) as cwd:
            link = os.path.join(cwd, WORK_DIR)
            self.assertTrue(os.path.islink(link))
            with open(os.path.join(link, "task-1.md"), "w") as f:
                f.write("task\n")
            self.assertTrue(os.path.isfile(os.path.join(self.repo, WORK_DIR, "task-1.md")))

    def test_removes_tree_and_worktree_on_exit(self):
        with early_plan_tree.early_plan_tree(self.repo, self.first) as cwd:
            self.assertEqual(len(self.worktrees()), 2)
        self.assertFalse(os.path.exists(cwd))
        self.assertEqual(len(self.worktrees()), 1)

    def test_removes_tree_on_error_and_keeps_the_link_target(self):
        work = os.path.join(self.repo, WORK_DIR)
        os.makedirs(work)
        with self.assertRaises(RuntimeError), early_plan_tree.early_plan_tree(self.repo, self.first) as cwd:
            raise RuntimeError("planner failed")
        self.assertFalse(os.path.exists(cwd))
        self.assertEqual(len(self.worktrees()), 1)
        self.assertTrue(os.path.isdir(work))

    def test_bad_commit_raises_and_leaves_nothing(self):
        with self.assertRaises(RuntimeError), early_plan_tree.early_plan_tree(self.repo, "0" * 40):
            pass
        self.assertEqual(len(self.worktrees()), 1)

    def test_local_settings_file_reaches_the_tree(self):
        with open(os.path.join(self.repo, LOCAL_CONFIG_FILE), "w") as f:
            json.dump({EARLY_PLAN_SETTING: True}, f)
        with early_plan_tree.early_plan_tree(self.repo, self.first) as cwd:
            self.assertIs(project(cwd).get(EARLY_PLAN_SETTING), True)
        self.assertFalse(os.path.lexists(os.path.join(cwd, LOCAL_CONFIG_FILE)))
        self.assertTrue(os.path.isfile(os.path.join(self.repo, LOCAL_CONFIG_FILE)))


class SubfolderLayout(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-tree-")
        self.addCleanup(shutil.rmtree, self.root, True)
        home = tempfile.mkdtemp(prefix="synthetic-home-")
        self.addCleanup(shutil.rmtree, home, True)
        patcher = mock.patch.dict(os.environ, {"HOME": home})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.workspace = os.path.join(self.root, "ws")
        self.repo = os.path.join(self.workspace, "repo")
        self.first = make_repo(self.repo)
        self.other = os.path.join(self.workspace, "other")
        os.makedirs(self.other)
        with open(os.path.join(self.other, "keep.txt"), "w") as f:
            f.write("keep\n")

    def test_scratch_holds_tree_under_repo_name_and_links_other_entries(self):
        with early_plan_tree.early_plan_tree(self.repo, self.first, workspace=self.workspace) as cwd:
            self.assertTrue(os.path.isfile(os.path.join(cwd, "repo", FIRST_FILE)))
            self.assertTrue(os.path.islink(os.path.join(cwd, "other")))
            self.assertTrue(os.path.isfile(os.path.join(cwd, "other", "keep.txt")))
            self.assertTrue(os.path.islink(os.path.join(cwd, "repo", WORK_DIR)))

    def test_exit_removes_scratch_and_keeps_link_targets(self):
        with early_plan_tree.early_plan_tree(self.repo, self.first, workspace=self.workspace) as cwd:
            pass
        self.assertFalse(os.path.exists(cwd))
        self.assertTrue(os.path.isfile(os.path.join(self.other, "keep.txt")))
        self.assertTrue(os.path.isdir(self.repo))
        self.assertEqual(len(git(self.repo, "worktree", "list").splitlines()), 1)

    def test_repo_outside_workspace_is_refused(self):
        with (
            self.assertRaises(ValueError),
            early_plan_tree.early_plan_tree(self.repo, self.first, workspace=os.path.join(self.workspace, "other")),
        ):
            pass


class TestrunFromRef(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-testrun-")
        self.addCleanup(shutil.rmtree, self.root, True)
        home = tempfile.mkdtemp(prefix="synthetic-home-")
        self.addCleanup(shutil.rmtree, home, True)
        patcher = mock.patch.dict(os.environ, {"HOME": home})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)
        self.first = make_repo(self.root)
        add_later_commit(self.root)
        with open(os.path.join(self.d, TASK_1 + ".md"), "w") as f:
            f.write(f"Type: code\nPredicted paths: {FIRST_FILE}\nTest: pytest -q x\n")
        with open(os.path.join(self.d, "TASKS.md"), "w") as f:
            f.write(f"## Tasks\n- [ ] {TASK_1} one - owner: haiku - review: wave W1, haiku\n\n## Graph\nwave 1: {TASK_1}\n")

    def seen_files(self, **kwargs) -> dict:
        """Run testrun_stage with a runner that records which files its worktree holds; -> the record."""
        seen = {}

        def run(wt, cmd, env):
            seen["later"] = os.path.exists(os.path.join(wt, LATER_FILE))
            return 0, "1 passed"

        plan_testrun.testrun_stage(self.d, self.root, runner=run, **kwargs)
        return seen

    def test_default_ref_is_head(self):
        self.assertTrue(self.seen_files()["later"])

    def test_ref_builds_the_worktree_from_that_commit(self):
        self.assertFalse(self.seen_files(ref=self.first)["later"])


PHASE_DIR = "p1"
FEATURE = "f"
PHASE_ROW = {"dir": PHASE_DIR, "goal": "g", "done_when": "true", "depends": [], "paths": ["x"], "status": "open", "tasks": 1}


class PlanEarlyChild(unittest.TestCase):
    """The plan-early subcommand: a workspace with one phase folder holding a planning record, a fake session that records its cwd."""

    def setUp(self):
        root = tempfile.mkdtemp(prefix="synthetic-early-")
        self.addCleanup(shutil.rmtree, root, True)
        home = tempfile.mkdtemp(prefix="synthetic-home-")
        self.addCleanup(shutil.rmtree, home, True)
        for patcher in (
            mock.patch.dict(os.environ, {"HOME": home, ENV_NO_CONTEXT: "1"}),
            mock.patch.object(early_plan_child.pf, "read_phases", return_value=[PHASE_ROW]),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.ws = os.path.join(root, "ws")
        self.first = make_repo(self.ws)
        add_later_commit(self.ws)
        self.folder = os.path.join(self.ws, WORK_DIR, FEATURE, "phases", PHASE_DIR)
        os.makedirs(self.folder)
        early_plan_state.write_record(self.folder, early_plan_state.EarlyPlanState(self.first, "", EARLY_PLAN_PLANNING, 1))
        self.cwds: list[str] = []
        self.seen: list[tuple] = []

    def note(self, who, path) -> None:
        """Record, while PATH still exists, the commit it is checked out at and whether it holds the later commit's file."""
        self.seen.append((who, git(path, "rev-parse", "HEAD"), os.path.exists(os.path.join(path, LATER_FILE))))

    def fake_session(self, args, cwd, *rest, **kw) -> dict:
        self.cwds.append(cwd)
        self.note(kw.get("role") or "architect", cwd)
        return {}

    def run_child(self, commit=None) -> int:
        ap = argparse.ArgumentParser()
        sub = ap.add_subparsers(dest="cmd", required=True)
        cli_feature.add_feature_command(sub)
        a = ap.parse_args(["plan-early", "--feature", FEATURE, "--phase", PHASE_DIR, "--commit", commit or self.first, "--dir", self.ws])
        a.session = self.fake_session
        return a.fn(a)

    def record(self):
        state = early_plan_state.read_record(self.folder)
        assert state is not None  # the setUp record is there until a test removes it
        return state

    def test_subcommand_plans_in_the_tree_and_records_failed_without_a_tasks_file(self):
        self.assertEqual(self.run_child(), 1)
        self.assertEqual(self.record().status, EARLY_PLAN_FAILED)
        self.assertEqual(len(self.cwds), 1)
        self.assertNotEqual(os.path.realpath(self.cwds[0]), os.path.realpath(self.ws))  # the session cwd is the tree, never the workspace
        self.assertEqual(self.seen, [("architect", self.first, False)])

    def test_context_testrun_and_review_all_use_the_tree_at_the_commit(self):
        def context(repo, *rest) -> str:
            self.note("context", repo)
            return "context\n"

        def testrun(folder, repo, **kw):
            self.note("testrun", repo)
            return 0, []

        def session(args, cwd, *rest, **kw) -> dict:
            with open(os.path.join(self.folder, "TASKS.md"), "w") as f:
                f.write("## Tasks\n")
            return record(args, cwd, *rest, **kw)

        record, self.fake_session = self.fake_session, session
        with (
            mock.patch.dict(os.environ, {ENV_NO_CONTEXT: ""}),
            mock.patch.object(plan_context, "phase_context", side_effect=context),
            mock.patch.object(plan_check_stage, "check_stage", return_value=(1, [])),
            mock.patch.object(plan_testrun, "testrun_stage", side_effect=testrun),
        ):
            self.run_child()
        names = [who for who, _, _ in self.seen]
        self.assertEqual(names[:4], ["context", "architect", "testrun", PLAN_REVIEWER])
        self.assertEqual({(head, later) for _, head, later in self.seen}, {(self.first, False)})

    def test_phase_lookup_that_raises_records_failed(self):
        with mock.patch.object(early_plan_child.pf, "read_phases", side_effect=OSError("no Plan.md")):
            self.assertEqual(self.run_child(), 1)
        self.assertEqual(self.record().status, EARLY_PLAN_FAILED)

    def test_project_config_that_raises_records_failed(self):
        with mock.patch.object(early_plan_child, "project", side_effect=ValueError("bad pipeline.json")):
            self.assertEqual(self.run_child(), 1)
        self.assertEqual(self.record().status, EARLY_PLAN_FAILED)

    def test_status_write_that_raises_exits_one(self):
        with mock.patch.object(cli_feature, "plan_phase", return_value=[]), mock.patch.object(early_plan_state, "write_record", side_effect=OSError("full")):
            self.assertEqual(self.run_child(), 1)

    def test_empty_problem_list_records_planned_at_the_commit(self):
        with mock.patch.object(cli_feature, "plan_phase", return_value=[]) as plan:
            self.assertEqual(self.run_child(), 0)
        self.assertEqual(self.record().status, EARLY_PLAN_PLANNED)
        self.assertEqual(self.record().planned_from, self.first)
        self.assertEqual(self.record().digest, early_plan_state.row_digest(PHASE_ROW))
        self.assertEqual(plan.call_args.args[1]["dir"], PHASE_DIR)

    def test_problems_record_failed(self):
        with mock.patch.object(cli_feature, "plan_phase", return_value=["p1: broken"]):
            self.assertEqual(self.run_child(), 1)
        self.assertEqual(self.record().status, EARLY_PLAN_FAILED)

    def test_raised_error_records_failed_and_releases_the_lock(self):
        with mock.patch.object(cli_feature, "plan_phase", side_effect=RuntimeError("boom")):
            self.assertEqual(self.run_child(), 1)
        self.assertEqual(self.record().status, EARLY_PLAN_FAILED)
        self.assertIsNone(plan_run_lock.take(self.ws, "again"))  # the lock was given back
        plan_run_lock.release(self.ws)

    def test_lock_take_that_raises_records_failed_and_starts_no_session(self):
        with mock.patch.object(plan_run_lock, "take", side_effect=PermissionError("no lock dir")), mock.patch.object(cli_feature, "plan_phase") as plan:
            self.assertEqual(self.run_child(), 1)
        plan.assert_not_called()
        self.assertEqual(self.record().status, EARLY_PLAN_FAILED)

    def test_refused_lock_starts_no_session_and_records_failed(self):
        self.assertIsNone(plan_run_lock.take(self.ws, "other"))
        self.addCleanup(plan_run_lock.release, self.ws)
        with mock.patch.object(cli_feature, "plan_phase") as plan:
            self.assertEqual(self.run_child(), 1)
        plan.assert_not_called()
        self.assertEqual(self.record().status, EARLY_PLAN_FAILED)

    def test_removed_record_gets_no_status(self):
        def remove_record(a, phase):
            os.remove(early_plan_state.record_path(self.folder))
            return []

        with mock.patch.object(cli_feature, "plan_phase", side_effect=remove_record):
            self.run_child()
        self.assertFalse(early_plan_state.holds_record(self.folder))

    def test_event_is_written_to_the_feature_metrics(self):
        with mock.patch.object(cli_feature, "plan_phase", return_value=[]):
            self.run_child()
        metrics_path = Ctx(Run(stage=FEATURE, dir=self.ws, session=None)).metrics
        events = [r for r in read_jsonl(metrics_path) if r.get("ev") == "early-plan"]
        self.assertEqual(len(events), 1)
        self.assertEqual((events[0]["phase"], events[0]["commit"], events[0]["status"]), (PHASE_DIR, self.first, EARLY_PLAN_PLANNED))
        self.assertIn("seconds", events[0])
        self.assertIn("cost_usd", events[0])


class ClosingFlagTest(unittest.TestCase):
    """The closing flag: a dispatch from graph._closing_phases reaches orch next with `closing` true; a task dispatch does not (C1)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name
        self.w = os.path.join(self.d, WORK_DIR, "stg")
        os.makedirs(self.w)
        warm = mock.patch.object(cli_orch, "warm_index")
        warm.start()
        self.addCleanup(warm.stop)

    def next_with(self, decision) -> dict:
        a = types.SimpleNamespace(dir=self.d, stage="stg", in_flight=frozenset())
        with mock.patch.object(cli_orch, "decide", return_value=decision):
            return cli_orch.next_decision(a)

    def test_closing_phase_dispatch_reaches_orch_next_with_closing(self):
        step = {"id": "audit-1", "agent": "auditor", "model": "sonnet", "task": "audit", "prompt": "", "role": "audit"}
        flags = {"retro": False}
        with (
            mock.patch.object(graph, "final_phases", return_value=iter([[step]])),
            mock.patch.object(graph, "run_phase", return_value={"action": "dispatch", "dispatches": [step]}),
        ):
            decision = graph._closing_phases(None, flags, [], [], 0)
        act = self.next_with(decision)
        self.assertEqual(act["action"], "dispatch")
        self.assertIs(act.get("closing"), True)

    def test_task_dispatch_reaches_orch_next_without_closing(self):
        step = {"id": "a1", "agent": "dev", "model": "sonnet", "task": "task-1", "prompt": "", "role": "dev"}
        act = self.next_with({"action": "dispatch", "dispatches": [step]})
        self.assertEqual(act["action"], "dispatch")
        self.assertNotIn("closing", act)

    def test_closing_ask_stays_an_ask_without_closing(self):
        with (
            mock.patch.object(graph, "final_phases", return_value=iter([[]])),
            mock.patch.object(graph, "run_phase", return_value={"action": "ask_main", "message": "stuck"}),
        ):
            decision = graph._closing_phases(None, {"retro": False}, [], [], 0)
        self.assertNotIn("closing", decision)
        self.assertEqual(decision["action"], "ask_main")


FEATURE_NAME = "feat"
CURRENT_DIR = "01-core"
NEXT_DIR = "02-next"
FINISH_DIR = "03-finish"
STAGE = f"{FEATURE_NAME}/phases/{CURRENT_DIR}"


def phase_row(name: str, status: str = "todo", depends=()) -> dict:
    """A Plan.md row dict as pf.read_phases gives it, with the fields the trigger reads."""
    return {"dir": name, "goal": name, "done_when": "true", "depends": list(depends), "paths": [], "status": status, "tasks": 1}


class EarlyPlanTrigger(unittest.TestCase):
    """The closing hook: starts the next phase's planner child only when every check passes, counts the start, and records a failed spawn (C1-C3)."""

    def setUp(self):
        root = tempfile.mkdtemp(prefix="synthetic-trigger-")
        self.addCleanup(shutil.rmtree, root, True)
        home = tempfile.mkdtemp(prefix="synthetic-home-")
        self.addCleanup(shutil.rmtree, home, True)
        patcher = mock.patch.dict(os.environ, {"HOME": home, ENV_NO_CONTEXT: "1"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.ws = os.path.join(root, "ws")
        self.head = make_repo(self.ws)
        git(self.ws, "branch", work_branch(project(self.ws), FEATURE_NAME))
        self.rows = [phase_row(CURRENT_DIR), phase_row(NEXT_DIR, depends=[CURRENT_DIR])]
        reader = mock.patch.object(early_plan_trigger.pf, "read_phases", side_effect=lambda a: self.rows)
        reader.start()
        self.addCleanup(reader.stop)
        self.spawned: list[list[str]] = []
        self.logs: list[str] = []
        self.folder = os.path.join(self.ws, WORK_DIR, FEATURE_NAME, "phases", NEXT_DIR)

    def enable(self) -> None:
        """Turn the early_plan project setting on for the workspace."""
        with open(os.path.join(self.ws, "pipeline.json"), "w", encoding="utf-8") as fh:
            fh.write('{"early_plan": true}\n')

    def run_at_closing(self, budget=None, dispatches=10, disp=0, cost=0.0, spawn=None) -> Ctx:
        """Run the closing hook for the running phase; -> the fake Ctx with its counters after the hook."""
        a = Run(dir=self.ws, stage=STAGE, feature=FEATURE_NAME, max_dispatches=dispatches, max_sessions=100, max_budget_usd=budget)
        c = cast("Ctx", types.SimpleNamespace(disp=disp, sessions=0, cost=cost, limit=0))  # test double: on_closing reads only disp/sessions/cost/limit

        def fake_spawn(argv: list[str], log: str) -> int:
            self.spawned.append(argv)
            self.logs.append(log)
            return CHILD_PID

        early_plan_trigger.on_closing(a, c, spawn=spawn or fake_spawn)
        return c

    def test_starts_the_next_planner_child_at_the_stage_head(self):
        self.enable()
        self.run_at_closing()
        self.assertEqual(len(self.spawned), 1)
        argv = self.spawned[0]
        self.assertEqual(argv[argv.index("--phase") + 1], NEXT_DIR)
        self.assertEqual(argv[argv.index("--commit") + 1], self.head)
        self.assertIn(early_plan_trigger.EARLY_PLAN_SUBCOMMAND, argv)
        self.assertEqual(self.logs, [os.path.join(self.folder, EARLY_PLAN_LOG)])
        record = early_plan_state.read_record(self.folder)
        assert record is not None  # mypy narrowing: read_record -> None only when no record was written
        self.assertEqual((record.status, record.planned_from, record.planner_pid), (EARLY_PLAN_PLANNING, self.head, CHILD_PID))

    def test_an_admitted_start_counts_as_one_architect_session(self):
        self.enable()
        c = self.run_at_closing()
        self.assertEqual((c.disp, c.sessions), (1, 1))

    def test_nothing_starts_for_the_finish_phase(self):
        self.enable()
        self.rows = [phase_row(CURRENT_DIR), phase_row(FINISH_DIR, depends=[CURRENT_DIR])]
        self.run_at_closing()
        self.assertEqual(self.spawned, [])
        self.assertFalse(early_plan_state.holds_record(self.folder))

    def test_nothing_starts_when_a_dependency_is_neither_done_nor_the_current_phase(self):
        self.enable()
        self.rows = [phase_row("00-base"), phase_row(CURRENT_DIR), phase_row(NEXT_DIR, depends=["00-base"])]
        self.run_at_closing()
        self.assertEqual(self.spawned, [])

    def test_nothing_starts_while_the_early_plan_setting_is_off(self):
        self.run_at_closing()
        self.assertEqual(self.spawned, [])

    def test_nothing_starts_with_a_pending_reexec(self):
        self.enable()
        with mock.patch.object(driver_reexec, "reexec_pending", return_value=True):
            self.run_at_closing()
        self.assertEqual(self.spawned, [])

    def test_nothing_starts_when_the_dispatch_limit_refuses_the_architect(self):
        self.enable()
        c = self.run_at_closing(dispatches=1, disp=1)
        self.assertEqual(self.spawned, [])
        self.assertFalse(early_plan_state.holds_record(self.folder))
        self.assertEqual(c.disp, 1)

    def test_nothing_starts_when_the_budget_is_already_spent(self):
        self.enable()
        self.run_at_closing(budget=1.0, cost=2.0)
        self.assertEqual(self.spawned, [])

    def test_nothing_starts_when_the_next_phase_already_has_tasks(self):
        self.enable()
        os.makedirs(self.folder)
        with open(os.path.join(self.folder, "TASKS.md"), "w", encoding="utf-8") as fh:
            fh.write("# tasks\n")
        self.run_at_closing()
        self.assertEqual(self.spawned, [])

    def test_nothing_starts_when_the_next_phase_already_has_a_record(self):
        self.enable()
        os.makedirs(self.folder)
        early_plan_state.write_record(self.folder, early_plan_state.EarlyPlanState(self.head, "", EARLY_PLAN_PLANNED, 0))
        self.run_at_closing()
        self.assertEqual(self.spawned, [])

    def test_a_child_that_finished_before_the_spawn_returns_keeps_its_final_status(self):
        self.enable()

        def child_finishes_first(argv: list[str], log: str) -> int:
            early_plan_state.write_record(self.folder, early_plan_state.EarlyPlanState(self.head, "", EARLY_PLAN_PLANNED, 0))
            return CHILD_PID

        self.run_at_closing(spawn=child_finishes_first)
        record = early_plan_state.read_record(self.folder)
        assert record is not None  # mypy narrowing: the child's final record above is on disk
        self.assertEqual((record.status, record.planner_pid), (EARLY_PLAN_PLANNED, 0))

    def test_a_spawn_error_records_failed_and_the_run_goes_on(self):
        self.enable()

        def failing_spawn(argv: list[str], log: str) -> int:
            raise OSError("no such interpreter")

        with mock.patch.object(early_plan_trigger, "swallowed") as logged:
            self.run_at_closing(spawn=failing_spawn)
        record = early_plan_state.read_record(self.folder)
        assert record is not None  # mypy narrowing: the failed spawn above wrote the record
        self.assertEqual(record.status, EARLY_PLAN_FAILED)
        self.assertEqual(logged.call_count, 1)
        self.assertEqual(logged.call_args.args[0], "early_plan_trigger.spawn")


class SpawnPlanner(unittest.TestCase):
    def setUp(self):
        root = tempfile.mkdtemp(prefix="synthetic-spawn-")
        self.addCleanup(shutil.rmtree, root, True)
        self.log = os.path.join(root, EARLY_PLAN_LOG)

    def test_returns_the_pid_of_the_started_child(self):
        with mock.patch.object(early_plan_trigger.subprocess, "Popen", return_value=types.SimpleNamespace(pid=CHILD_PID)) as popen:
            tracked: list[int] = []

            def track(child) -> int:
                tracked.append(child.pid)
                return child.pid

            self.assertEqual(early_plan_trigger.spawn_planner(["x"], self.log, track), CHILD_PID)
        self.assertEqual(tracked, [CHILD_PID])
        self.assertEqual(popen.call_args.args, (["x"],))
        self.assertTrue(popen.call_args.kwargs["start_new_session"])

    def test_child_output_goes_to_the_log_file_not_the_inherited_fds(self):
        with mock.patch.object(early_plan_trigger.subprocess, "Popen", return_value=types.SimpleNamespace(pid=CHILD_PID)) as popen:
            early_plan_trigger.spawn_planner(["x"], self.log, lambda child: child.pid)
        stdout, stderr = popen.call_args.kwargs["stdout"], popen.call_args.kwargs["stderr"]
        self.assertEqual((stdout.name, stderr.name), (self.log, self.log))
        self.assertTrue(os.path.isfile(self.log))


class SharedPlannerChildren(unittest.TestCase):
    def test_every_phase_of_a_run_gets_the_same_planner_children(self):
        root = tempfile.mkdtemp(prefix="synthetic-wiring-")
        self.addCleanup(shutil.rmtree, root, True)
        a = types.SimpleNamespace(dir=root, feature=FEATURE_NAME, dry_run=False)
        picks = [(phase_row(CURRENT_DIR), None), (phase_row(NEXT_DIR), None), (None, 0)]
        with (
            mock.patch.object(cli_feature, "_ready_to_run", return_value=None),
            mock.patch.object(cli_feature.pf, "ensure_finish", return_value=False),
            mock.patch.object(cli_feature, "_single_stage", return_value=False),
            mock.patch.object(cli_feature, "_pick_phase", side_effect=picks),
            mock.patch.object(cli_feature, "_run_phase", return_value=None) as run_phase,
        ):
            self.assertEqual(cli_feature._feature(a), 0)
        first, second = (call.args[2] for call in run_phase.call_args_list)
        self.assertIs(first, second)


class EarlyPlanSetting(unittest.TestCase):
    """The early_plan project setting is off by default; test_early_plan_repo_setting.py pins that this repo turns it on."""

    def test_default_stays_off_for_a_workspace_without_pipeline_json(self):
        root = tempfile.mkdtemp(prefix="synthetic-setting-")
        self.addCleanup(shutil.rmtree, root, True)
        home = tempfile.mkdtemp(prefix="synthetic-home-")
        self.addCleanup(shutil.rmtree, home, True)
        patcher = mock.patch.dict(os.environ, {"HOME": home})
        patcher.start()
        self.addCleanup(patcher.stop)
        ws = os.path.join(root, "ws")
        make_repo(ws)
        self.assertIs(project(ws).get(EARLY_PLAN_SETTING), False)


if __name__ == "__main__":
    unittest.main()
