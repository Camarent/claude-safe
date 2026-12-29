"""early_plan_tree: a detached worktree at a fixed commit, its scratch layout and its cleanup, and testrun_stage built from a ref.
Synthetic git repos under a temp dir; HOME points at a temp dir for every child, so no real home is read or written."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from localmodel import plan_context
from pipeline import cli_feature, cli_orch, early_plan_child, early_plan_state, early_plan_tree, graph, plan_check_stage, plan_run_lock, plan_testrun
from pipeline.configuration import EARLY_PLAN_FAILED, EARLY_PLAN_PLANNED, EARLY_PLAN_PLANNING, ENV_NO_CONTEXT, WORK_DIR
from pipeline.ctx import Ctx
from pipeline.run import Run
from pipeline.util import read_jsonl

TASK_1 = "task-1"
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
        self.assertEqual(names[:4], ["context", "architect", "testrun", cli_feature.PLAN_REVIEWER])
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


if __name__ == "__main__":
    unittest.main()
